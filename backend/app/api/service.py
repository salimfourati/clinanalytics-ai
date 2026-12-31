"""Cycle de vie du pipeline et isolation des conversations en mémoire."""
from dataclasses import dataclass
from threading import Lock
from time import monotonic, perf_counter
from typing import Callable
from uuid import UUID, uuid4

from fastapi import HTTPException

from backend.app.agent.graph import build_graph, run_turn
from backend.app.api.presentation import adapt_response
from backend.app.api.schemas import ChatRequest, SessionResponse

SESSION_TTL = 30 * 60
MAX_SESSIONS = 16
MAX_TURNS = 20


@dataclass
class Session:
    touched: float
    turns: int = 0


class Runtime:
    """One pipeline per process. Serialize calls because provider.last_usage and
    the local embedding model are mutable; reject concurrent calls, never duplicate them.
    """

    def __init__(self, graph, audit=None, engine=None, *, clock: Callable = monotonic,
                 ttl=SESSION_TTL, max_sessions=MAX_SESSIONS, max_turns=MAX_TURNS):
        self.graph = graph
        self.audit = audit
        self.engine = engine
        self.clock = clock
        self.ttl = ttl
        self.max_sessions = max_sessions
        self.max_turns = max_turns
        self.sessions: dict[UUID, Session] = {}
        self.lock = Lock()

    def _enter(self):
        if not self.lock.acquire(blocking=False):
            raise HTTPException(409, "Une analyse est déjà en cours. Réessayez après sa fin.")

    def _delete(self, token: UUID):
        if token in self.sessions:
            # InMemorySaver removes checkpoints, writes and blobs associated with the thread.
            self.graph.checkpointer.delete_thread(str(token))
            self.sessions.pop(token, None)

    def _expire(self):
        now = self.clock()
        for token, session in list(self.sessions.items()):
            if now - session.touched >= self.ttl:
                self._delete(token)

    def create_session(self):
        self._enter()
        try:
            self._expire()
            if len(self.sessions) >= self.max_sessions:
                raise HTTPException(503, "Trop de conversations actives. Fermez-en une ou attendez leur expiration.")
            token = uuid4()
            self.sessions[token] = Session(self.clock())
            return SessionResponse(session_id=token, expires_in_seconds=self.ttl, max_turns=self.max_turns)
        finally:
            self.lock.release()

    def close_session(self, token):
        self._enter()
        try:
            self._expire()
            # Idempotent: closing an unknown/expired conversation does not reveal its existence.
            self._delete(token)
        finally:
            self.lock.release()

    def chat(self, request: ChatRequest):
        self._enter()
        try:
            self._expire()
            session = self.sessions.get(request.session_id)
            if session is None:
                raise HTTPException(404, "Conversation expirée ou inconnue. Commencez une nouvelle conversation.")
            if session.turns >= self.max_turns:
                raise HTTPException(409, "Limite de conversation atteinte. Commencez une nouvelle conversation.")
            start = perf_counter()
            # Count attempted turns, including provider errors, to bound checkpoint growth.
            session.turns += 1
            try:
                state = run_turn(self.graph, request.question, str(request.session_id), audit=self.audit)
                return adapt_response(state, request.session_id, perf_counter() - start,
                                      self.max_turns - session.turns)
            finally:
                session.touched = self.clock()
        finally:
            self.lock.release()

    def close(self):
        try:
            for token in list(self.sessions):
                self._delete(token)
        finally:
            try:
                if self.audit is not None:
                    self.audit.close()
            finally:
                if self.engine is not None:
                    self.engine.dispose()


def build_runtime():
    # Lazy imports ensure offline API schema/tests don't load embeddings or open a DB.
    from backend.app.analytics.pipeline import analyze_result
    from backend.app.analytics.provider import AnalyticsProvider
    from backend.app.agent.llm import GeminiConversation
    from backend.app.database.connection import get_engine
    from backend.app.database.introspection import describe_schema
    from backend.app.llm.provider import get_provider
    from backend.app.rag.embeddings import Embedder
    from backend.app.rag.retriever import Retriever
    from backend.app.security.audit import AuditLog
    from backend.app.security.check_permissions import require_secure_permissions

    engine = get_engine()
    audit = None
    try:
        # Same fail-closed audit as the CLI, before any analysis.
        require_secure_permissions(engine)
        provider = get_provider()
        sql_provider = AnalyticsProvider(provider)
        graph = build_graph(engine, sql_provider, describe_schema(engine), Retriever(engine, Embedder()),
                            GeminiConversation(provider), analytics_fn=analyze_result, grounded_synthesis=True)
        try:
            audit = AuditLog()
        except OSError:
            # API responses expose audit_written=False if the log could not be opened.
            pass
        return Runtime(graph, audit=audit, engine=engine)
    except Exception:
        if audit is not None:
            audit.close()
        engine.dispose()
        raise
