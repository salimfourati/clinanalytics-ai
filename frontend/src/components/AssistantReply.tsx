import { AlertCircle } from 'lucide-react';
import type { ChatResponse } from '../types';
import ChartView from './ChartView';
import ResultTable from './ResultTable';
import StatisticsView from './StatisticsView';

const errorMessages: Record<string, string> = {
  model_error: 'Le service d’analyse est momentanément indisponible. Réessayez.',
  retrieval_error: 'Le service d’analyse est momentanément indisponible. Réessayez.',
  database_error: 'Les données sont momentanément indisponibles. Réessayez.',
  pipeline_error: 'L’analyse a échoué. Réessayez.',
  workflow_error: 'L’analyse a échoué. Réessayez.',
  rejected: 'Analyse bloquée par les règles de consultation.',
};

export default function AssistantReply({ response }: { response: ChatResponse }) {
  const success = response.outcome === 'executed';
  const chart = response.analytics?.chart;
  const stat = response.analytics?.statistics;
  const result = response.result;
  const answer = success ? response.answer :
    (errorMessages[response.outcome] || response.answer || 'Analyse indisponible.');
  const warnings = [...new Set(response.analytics?.warnings ?? [])];

  return <article className={success ? 'assistant-reply' : 'assistant-reply reply-unavailable'} aria-label="Réponse">
    <div className="reply-body">
      {answer && <p className="answer-text">{answer}</p>}
      {!response.audit_written && <p className="notice"><AlertCircle size={16} /><span>Enregistrement de l’analyse non confirmé.</span></p>}
      {warnings.map((warning, i) => (
        <p className="notice" key={i}><AlertCircle size={16} /><span>{warning}</span></p>
      ))}
      {success && result?.truncated && <p className="notice"><AlertCircle size={16} /><span>Affichage limité à {result.returned_count} lignes.</span></p>}
      {success && stat && <StatisticsView stats={stat} />}
      {success && chart && <ChartView chart={chart} />}
      {success && result && (result.rows.length > 0 || result.truncated) &&
        <ResultTable result={result} defaultOpen={!chart && !stat && (result.rows.length > 1 || result.columns.length > 1)} />}
    </div>
  </article>;
}
