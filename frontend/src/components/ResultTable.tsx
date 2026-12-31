import { useState } from 'react';
import { Download, ChevronLeft, ChevronRight, Table2 } from 'lucide-react';
import type { SqlResult } from '../types';
import { formatCell, label, saveCsv } from '../format';

const PAGE_SIZE = 10;
export default function ResultTable({ result, defaultOpen }: { result: SqlResult; defaultOpen: boolean }) {
  const [page, setPage] = useState(0);
  const pages = Math.max(1, Math.ceil(result.rows.length / PAGE_SIZE));
  const slice = result.rows.slice(page * PAGE_SIZE, (page + 1) * PAGE_SIZE);
  return (
    <details className="detail-panel" open={defaultOpen}>
      <summary><Table2 size={17} /><span>Données</span><span className="detail-count">{result.returned_count} ligne{result.returned_count !== 1 ? 's' : ''}</span></summary>
      <div className="detail-body">
        {result.truncated && <p className="notice">Affichage limité aux {result.returned_count} premières lignes. Ce résultat n’est pas exhaustif.</p>}
        {result.rows.length === 0 ? <p className="muted">Aucune ligne retournée.</p> : <>
          <div className="table-scroll" tabIndex={0} aria-label="Résultats tabulaires">
            <table>
              <thead><tr>{result.columns.map((c, i) => <th key={i} scope="col" title={c}>{label(c)}</th>)}</tr></thead>
              <tbody>{slice.map((row, i) => <tr key={i}>{row.map((cell, j) => <td key={j} title={formatCell(cell)}>{formatCell(cell)}</td>)}</tr>)}</tbody>
            </table>
          </div>
          <div className="table-footer">
            <span>{page * PAGE_SIZE + 1}–{Math.min((page + 1) * PAGE_SIZE, result.rows.length)} sur {result.rows.length}</span>
            <div className="pagination">
              <button type="button" className="icon-btn" aria-label="Page précédente" disabled={page === 0} onClick={() => setPage(p => p - 1)}><ChevronLeft size={17} /></button>
              <span>{page + 1}/{pages}</span>
              <button type="button" className="icon-btn" aria-label="Page suivante" disabled={page + 1 === pages} onClick={() => setPage(p => p + 1)}><ChevronRight size={17} /></button>
            </div>
            <button type="button" onClick={() => saveCsv(result)} className="secondary-btn"><Download size={15} /> CSV</button>
          </div>
        </>}
      </div>
    </details>
  );
}
