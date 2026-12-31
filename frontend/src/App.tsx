import { useEffect, useRef, useState, type FormEvent, type KeyboardEvent } from 'react';
import {
  Activity, ArrowRight, ArrowUp, BarChart3, ChartNoAxesCombined, Database, HeartPulse,
  LoaderCircle, Menu, MessageSquare, Plus, RefreshCw, Users, X,
} from 'lucide-react';
import { api, ApiError } from './api';
import type { Session, Turn } from './types';
import AssistantReply from './components/AssistantReply';

const MAX_QUESTION = 2000;
const examples = [
  { icon: Users, label: 'Population', question: 'Comment se répartissent les patients par genre ?' },
  { icon: HeartPulse, label: 'Activité de soins', question: 'Comment évolue le nombre de passages aux urgences par année ?' },
  { icon: ChartNoAxesCombined, label: 'Mesures cliniques', question: 'Quelle est la pression artérielle systolique moyenne ?' },
  { icon: BarChart3, label: 'Affections et constats', question: 'Quels constats cliniques sont les plus fréquemment enregistrés ?' },
];

export default function App() {
  const [health, setHealth] = useState<'checking' | 'ready' | 'offline'>('checking');
  const [session, setSession] = useState<Session | null>(null);
  const [turns, setTurns] = useState<Turn[]>([]);
  const [question, setQuestion] = useState('');
  const [busy, setBusy] = useState(false);
  const [resetting, setResetting] = useState(false);
  const [serviceError, setServiceError] = useState('');
  const [sidebar, setSidebar] = useState(false);
  const [turnsRemaining, setTurnsRemaining] = useState<number | null>(null);
  const gate = useRef(false);
  const input = useRef<HTMLTextAreaElement>(null);
  const bottom = useRef<HTMLDivElement>(null);

  async function checkHealth() {
    setHealth('checking');
    try {
      const value = await api.health();
      setHealth(value.status === 'ready' ? 'ready' : 'offline');
    } catch { setHealth('offline'); }
  }
  useEffect(() => { void checkHealth(); }, []);
  useEffect(() => { bottom.current?.scrollIntoView({ behavior: 'smooth', block: 'end' }); }, [turns, busy]);

  function chooseExample(value: string) {
    setQuestion(value);
    input.current?.focus();
  }

  async function send(event?: FormEvent) {
    event?.preventDefault();
    const text = question.trim();
    if (gate.current || !text || text.length > MAX_QUESTION || health !== 'ready' || turnsRemaining === 0) return;
    gate.current = true;
    setBusy(true);
    setServiceError('');
    setQuestion('');
    const id = crypto.randomUUID();
    setTurns(previous => [...previous, { id, question: text }]);
    try {
      let active = session;
      if (!active) {
        active = await api.createSession();
        setSession(active);
        setTurnsRemaining(active.max_turns);
      }
      const response = await api.chat(active.session_id, text);
      if (response.session_id !== active.session_id) throw new Error('Conversation incohérente.');
      setTurns(previous => previous.map(t => t.id === id ? { ...t, response } : t));
      setTurnsRemaining(response.turns_remaining);
    } catch (error) {
      const message = error instanceof Error ? error.message : 'Une erreur est survenue.';
      setTurns(previous => previous.map(t => t.id === id ? { ...t, error: message } : t));
      if (error instanceof ApiError && (error.status === 0 || error.status >= 500)) void checkHealth();
      if (error instanceof ApiError && error.status === 404) {
        setTurnsRemaining(0);
        setServiceError('Cette session a expiré. Démarrez une nouvelle analyse.');
      } else if (error instanceof ApiError && error.status === 409 && message.includes('Limite')) {
        setTurnsRemaining(0);
      }
    } finally {
      gate.current = false;
      setBusy(false);
      input.current?.focus();
    }
  }

  async function newConversation() {
    if (gate.current) return;
    gate.current = true;
    setResetting(true);
    setServiceError('');
    try {
      if (session) await api.closeSession(session.session_id);
      setSession(null);
      setTurns([]);
      setQuestion('');
      setTurnsRemaining(null);
      setSidebar(false);
    } catch (error) {
      setServiceError(error instanceof Error ? error.message : 'Impossible de démarrer une nouvelle analyse.');
    } finally {
      gate.current = false;
      setResetting(false);
      input.current?.focus();
    }
  }

  function keyDown(event: KeyboardEvent<HTMLTextAreaElement>) {
    if (event.key === 'Enter' && !event.shiftKey && !event.nativeEvent.isComposing) {
      event.preventDefault();
      void send();
    }
  }
  const disabled = busy || resetting || health !== 'ready' || turnsRemaining === 0;
  const healthLabel = health === 'ready' ? 'Service disponible' : health === 'checking' ? 'Connexion…' : 'Service indisponible';

  return <div className="app-shell">
    {sidebar && <button className="sidebar-overlay" type="button" aria-label="Fermer le menu" onClick={() => setSidebar(false)} />}
    <aside className={`sidebar ${sidebar ? 'sidebar-open' : ''}`}>
      <div className="brand">
        <div className="brand-mark"><Activity size={26} strokeWidth={2.2} /></div>
        <div><div className="brand-name">ClinAnalytics<span> AI</span></div><div className="brand-sub">Analyse de données cliniques</div></div>
        <button className="icon-btn mobile-close" type="button" aria-label="Fermer le menu" onClick={() => setSidebar(false)}><X size={20} /></button>
      </div>
      <button className="new-conversation" type="button" onClick={() => void newConversation()} disabled={busy || resetting}>
        {resetting ? <LoaderCircle className="spin" size={19} /> : <Plus size={19} />} Nouvelle analyse
      </button>
      <nav className="sidebar-nav" aria-label="Questions de la conversation">
        <h2>Historique de la session</h2>
        {turns.length === 0 ? <p className="sidebar-empty">Aucune question pour le moment.</p> :
          turns.map(turn => <button type="button" key={turn.id} className="history-item" title={turn.question}
            onClick={() => { document.getElementById(turn.id)?.scrollIntoView({ behavior: 'smooth' }); setSidebar(false); }}>
            <MessageSquare size={15} /><span>{turn.question}</span>
          </button>)}
      </nav>
      <div className="dataset-panel">
        <div className="dataset-icon"><Database size={19} /></div>
        <div><h2>Jeu de données</h2><p>Synthea</p></div>
      </div>
    </aside>
    <main className="workspace">
      <header className="topbar">
        <div className="topbar-left">
          <button type="button" className="icon-btn mobile-menu" aria-label="Ouvrir le menu" onClick={() => setSidebar(true)}><Menu size={23} /></button>
          <div className="page-title">Espace d’analyse</div>
        </div>
        <div className="topbar-status">
          <span className={`connection ${health}`}><span className="status-dot" />{healthLabel}</span>
          {health === 'offline' && <button className="icon-btn" aria-label="Réessayer la connexion" title="Réessayer la connexion" onClick={() => void checkHealth()}><RefreshCw size={17} /></button>}
        </div>
      </header>
      <div className="conversation-scroll">
        <div className="conversation-content">
          {health === 'offline' && <div className="offline-banner">Le service est indisponible. <button onClick={() => void checkHealth()}>Réessayer</button></div>}
          {!turns.length && <section className="welcome">
            <h1>Explorer les données de santé</h1>
            <p>Exemples de recherches</p>
            <div className="example-grid">
              {examples.map(({ icon: Icon, label, question: example }) =>
                <button type="button" key={label} className="example-card" onClick={() => chooseExample(example)} disabled={busy || resetting}>
                  <span className="example-icon"><Icon size={20} /></span>
                  <span className="example-text"><strong>{label}</strong><span>{example}</span></span>
                  <ArrowRight size={17} className="example-arrow" />
                </button>)}
            </div>
          </section>}
          {!!turns.length && <div className="turn-list">
            {turns.map(turn => <section className="turn" id={turn.id} key={turn.id}>
              <div className="user-row"><div className="user-bubble">{turn.question}</div></div>
              {turn.response ? <AssistantReply response={turn.response} /> : turn.error ?
                <div role="alert" className="error-card"><p>{turn.error}</p></div> :
                <div className="pending" role="status"><LoaderCircle size={20} className="spin" /><span>Analyse en cours…</span></div>}
            </section>)}
          </div>}
          <div ref={bottom} />
        </div>
      </div>
      <footer className="composer-area">
        <div className="composer-wrap">
          {serviceError && <p className="notice" role="alert">{serviceError}</p>}
          {turnsRemaining === 0 && <p className="notice">Démarrez une nouvelle analyse pour continuer.</p>}
          <form className="composer" onSubmit={send}>
            <textarea ref={input} value={question} onChange={e => setQuestion(e.target.value)} onKeyDown={keyDown}
              aria-label="Votre question clinique" placeholder="Posez votre question…" maxLength={MAX_QUESTION} rows={2}
              disabled={busy || resetting || turnsRemaining === 0}/>
            <div className="composer-controls">
              <span className="input-hint">Entrée pour envoyer</span>
              <div className="send-controls">{question.length >= MAX_QUESTION * 0.9 && <span className="question-count">{question.length}/{MAX_QUESTION}</span>}
                <button className="send-btn" type="submit" disabled={disabled || !question.trim()} aria-label="Envoyer la question" title="Envoyer la question">
                  {busy ? <LoaderCircle size={21} className="spin" /> : <ArrowUp size={22} strokeWidth={2.5} />}
                </button>
              </div>
            </div>
          </form>
          <div className="composer-disclosure">Démonstration · Données synthétiques</div>
        </div>
      </footer>
    </main>
  </div>;
}
