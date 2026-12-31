import { formatStat, label } from '../format';
import type { JsonValue } from '../types';

const metrics = ['n', 'mean', 'median', 'std_sample', 'min', 'q1', 'q3', 'max'];
const methodNames: Record<string, string> = {
  describe: 'Statistiques descriptives', age_description: 'Statistiques des âges',
  group_summary: 'Statistiques par groupe', pearson: 'Corrélation de Pearson', spearman: 'Corrélation de Spearman',
};
const isRecord = (v: JsonValue): v is Record<string, JsonValue> => !!v && typeof v === 'object' && !Array.isArray(v);

export default function StatisticsView({ stats }: { stats: Record<string, JsonValue> }) {
  const method = String(stats.method ?? '');
  const groups = Array.isArray(stats.groups) ? stats.groups.filter(isRecord) : [];
  const unit = typeof stats.unit === 'string' ? stats.unit : '';
  const fields = method === 'pearson' || method === 'spearman' ? ['coefficient', 'n_valid', 'n_excluded'] : metrics.filter(m => m in stats);
  return <section className="statistics">
    <h3>{methodNames[method] || 'Statistiques'}</h3>
    {groups.length > 0 ? <div className="table-scroll">
      <table><thead><tr><th>Groupe</th>{metrics.map(k => <th key={k}>{k === 'n' ? 'Effectif' : label(k)}</th>)}</tr></thead>
        <tbody>{groups.map((g, i) => <tr key={i}><td>{formatStat(g.group)}</td>{metrics.map(k => <td key={k}>{formatStat(g[k])}</td>)}</tr>)}</tbody>
      </table>
    </div> : <div className="metric-grid">
      {fields.map(k => <div className="metric" key={k}>
        <span>{k === 'n' ? 'Effectif' : label(k)}</span>
        <strong>{formatStat(stats[k])}{unit && !['n', 'coefficient', 'n_valid', 'n_excluded'].includes(k) && stats[k] !== null ? <small> {unit}</small> : null}</strong>
      </div>)}
    </div>}
    {groups.length > 0 && unit && <p className="subtle">Unité des valeurs : {unit}</p>}
    {typeof stats.n_excluded === 'number' && stats.n_excluded > 0 && <p className="notice">{stats.n_excluded} {stats.n_excluded === 1 ? 'ligne exclue' : 'lignes exclues'} du calcul.</p>}
    {typeof stats.reference_date === 'string' && <p className="subtle">Date de référence : {stats.reference_date}</p>}
    {Array.isArray(stats.notes) && stats.notes.map((note, i) => <p className="subtle" key={i}>{String(note) === 'Coefficient descriptif seulement ; ni p-value, ni preuve de causalité, ni conclusion clinique.' ? 'Corrélation descriptive, sans test de significativité ni conclusion causale ou clinique.' : String(note)}</p>)}
  </section>;
}
