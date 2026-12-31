import type { JsonValue, SqlResult } from './types';

const labels: Record<string, string> = {
  gender: 'Genre administratif', birth_date: 'Date de naissance', patient_id: 'Identifiant patient',
  encounter_class: 'Type de prise en charge', patient_count: 'Nombre de patients', encounter_count: 'Nombre de rencontres',
  observation_count: 'Nombre de mesures', condition_count: 'Nombre d’affections et constats', n: 'Effectif', count: 'Effectif',
  year: 'Année', age_years: 'Âge (ans)', pas: 'Pression systolique', pad: 'Pression diastolique',
  n_rows: 'Lignes analysées', n_valid: 'Valeurs valides', n_excluded: 'Lignes exclues',
  mean: 'Moyenne', median: 'Médiane', std_sample: 'Écart-type', min: 'Minimum', max: 'Maximum',
  q1: '1er quartile', q3: '3e quartile', coefficient: 'Coefficient', group: 'Groupe',
  n_valid_pairs: 'Paires valides', height: 'Taille', weight: 'Poids', visits: 'Rencontres',
};
export const label = (s: string) => labels[s] ?? s.replaceAll('_', ' ').replace(/^./, c => c.toUpperCase());

export function formatCell(v: JsonValue | undefined): string {
  if (v === null || v === undefined) return '—';
  if (typeof v === 'object') return JSON.stringify(v);
  if (typeof v === 'boolean') return v ? 'Oui' : 'Non';
  // Preserve exact numerical strings from PostgreSQL (e.g., Decimal or large integers).
  return String(v);
}
const categoryLabels: Record<string, Record<string, string>> = {
  gender: { female: 'Féminin', male: 'Masculin', other: 'Autre', unknown: 'Inconnu' },
  encounter_class: { AMB: 'Ambulatoire', EMER: 'Urgences', IMP: 'Hospitalisation', HH: 'Soins à domicile', VR: 'À distance' },
};

export function formatDisplayCell(v: JsonValue | undefined, column: string): string {
  if (typeof v === 'string') {
    const translations = categoryLabels[column.toLowerCase()];
    if (translations && Object.hasOwn(translations, v)) return translations[v];
  }
  if (typeof v === 'number' && Number.isSafeInteger(v)) return new Intl.NumberFormat('fr-FR').format(v);
  return formatCell(v);
}

export function formatStat(v: JsonValue | undefined): string {
  if (typeof v === 'number') return new Intl.NumberFormat('fr-FR', { maximumFractionDigits: 3 }).format(v);
  return formatCell(v);
}

function csvCell(v: JsonValue): string {
  let value = v === null ? '' : typeof v === 'object' ? JSON.stringify(v) : String(v);
  // Mitigate spreadsheet formula injection from text/JSON fields and SQL aliases.
  if (typeof v !== 'number' && /^[\s\u0000-\u0020]*[=+\-@]/.test(value)) value = "'" + value;
  if (/^[\t\r\n]/.test(value)) value = "'" + value;
  return '"' + value.replaceAll('"', '""') + '"';
}
export function csvText(result: SqlResult): string {
  return '\ufeff' + [result.columns.map(csvCell).join(';'), ...result.rows.map(row => row.map(csvCell).join(';'))].join('\r\n');
}
export function saveCsv(result: SqlResult) {
  const href = URL.createObjectURL(new Blob([csvText(result)], { type: 'text/csv;charset=utf-8' }));
  const link = document.createElement('a');
  link.href = href;
  link.download = 'clinanalytics-resultats.csv';
  document.body.appendChild(link);
  link.click();
  link.remove();
  window.setTimeout(() => URL.revokeObjectURL(href), 1000);
}

export function todayIso() {
  const date = new Date();
  const pad = (n: number) => String(n).padStart(2, '0');
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}`;
}
