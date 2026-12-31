import { useState } from 'react';
import { Activity, AlertCircle, CheckCircle2, Code2, Copy, Database, Info, ShieldCheck } from 'lucide-react';
import type { ChatResponse } from '../types';
import ChartView from './ChartView';
import ResultTable from './ResultTable';
import StatisticsView from './StatisticsView';

const outcomes: Record<string, string> = {
  executed: 'Analyse terminée', not_executed: 'Demande non exécutée', rejected: 'Requête bloquée',
  model_error: 'Modèle indisponible', retrieval_error: 'Contexte indisponible',
  database_error: 'Erreur de données', pipeline_error: 'Erreur du pipeline', workflow_error: 'Erreur du workflow',
};

export default function AssistantReply({ response }: { response: ChatResponse }) {
  const [copied, setCopied] = useState(false);
  const success = response.outcome === 'executed';
  const ambiguous = response.status === 'ambiguous' && response.outcome === 'not_executed';
  const chart = response.analytics?.chart;
  const stat = response.analytics?.statistics;
  const displayStatus = ambiguous ? 'Précision nécessaire' : outcomes[response.outcome] || 'Analyse non disponible';

  async function copySql() {
    try {
      await navigator.clipboard.writeText(response.result?.sql ?? '');
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1800);
    } catch {
      setCopied(false);
    }
  }

  return <article className="assistant-reply">
    <div className="assistant-meta">
      <div className="assistant-avatar"><Activity size={17} aria-hidden="true" /></div>
      <div className="assistant-name">ClinAnalytics</div>
      <span className={success ? 'reply-status success' : 'reply-status caution'}>
        {success ? <CheckCircle2 size={14} /> : <Info size={14} />}{displayStatus}
      </span>
      <span className="duration">{response.latency_s.toLocaleString('fr-FR', { maximumFractionDigits: 2 })} s</span>
    </div>
    <div className="reply-body">
      <p className="answer-text">{response.answer}</p>
      {!response.audit_written && <p className="notice"><AlertCircle size={16} /><span>La journalisation locale de cette analyse n’a pas été confirmée.</span></p>}
      {!!response.analytics?.warnings.length && response.analytics.warnings.map((w, i) => (
        <p className="notice" key={i}><AlertCircle size={16} /><span>{w}</span></p>
      ))}
      {response.result?.truncated && <p className="notice"><AlertCircle size={16} /><span>Résultat limité à {response.result.returned_count} lignes.</span></p>}
      {success && stat && <StatisticsView stats={stat} />}
      {success && chart && <ChartView chart={chart} />}
      {success && response.result && <ResultTable result={response.result} defaultOpen={!chart && !stat && response.result.rows.length > 1} />}
      <details className="detail-panel technical">
        <summary><ShieldCheck size={17} /><span>Traçabilité de l'analyse</span></summary>
        <div className="detail-body trace-body">
          {response.explanation && <div className="trace-section"><h4>Plan d'analyse proposé</h4><p>{response.explanation}</p></div>}
          {response.result && <div className="trace-section">
            <div className="trace-heading"><h4><Code2 size={16} /> Requête SQL validée</h4><button type="button" className="secondary-btn" onClick={copySql}><Copy size={15} /> {copied ? 'Copié' : 'Copier'}</button></div>
            <pre><code>{response.result.sql}</code></pre>
          </div>}
          {!!response.sources.length && <div className="trace-section">
            <h4><Database size={16} /> Contexte clinique récupéré</h4>
            <ul className="source-list">{response.sources.map(s => <li key={s.id}><span>{s.title}</span><small>{s.category}</small></li>)}</ul>
            <p className="subtle">Documents de connaissances utilisés pour enrichir la requête, et non des sources directes du résultat SQL.</p>
          </div>}
          <div className="trace-section"><h4>Étapes du pipeline</h4>
            <div className="steps">{response.steps.map((step, i) => <span key={i}>{step}</span>)}</div>
            <p className="subtle">Identifiant : {response.request_id} · Appels LLM : {response.model_calls ?? '—'} · Audit : {response.audit_written ? 'écrit' : 'non confirmé'}</p>
          </div>
        </div>
      </details>
    </div>
  </article>;
}
