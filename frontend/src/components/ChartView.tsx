import { useEffect, useRef, useState } from 'react';
import { ChartNoAxesCombined, Info, LoaderCircle } from 'lucide-react';
import type { Chart } from '../types';

export default function ChartView({ chart }: { chart: Chart }) {
  const container = useRef<HTMLDivElement>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(false);

  useEffect(() => {
    let cancelled = false;
    let cleanup: (() => void) | undefined;
    const element = container.current;
    if (!element) return;
    setLoading(true);
    setError(false);
    void (async () => {
      try {
        const { default: Plotly } = await import('plotly.js-cartesian-dist-min');
        if (cancelled) return;
        // JSON produced by the trusted backend; clone it because Plotly may mutate it.
        const figure = structuredClone(chart.figure);
        const layout = {
          ...figure.layout,
          // Title is rendered as an accessible, natural heading outside the canvas.
          title: { text: '' },
          autosize: true,
          height: 330,
          margin: { l: 68, r: 28, t: 16, b: 62 },
          paper_bgcolor: '#ffffff',
          plot_bgcolor: '#ffffff',
          font: { family: 'Inter, system-ui, sans-serif', size: 12, color: '#38514c' },
        };
        // Drop fixed widths so the result card can shrink on small displays.
        delete (layout as Record<string, unknown>).width;
        cleanup = () => Plotly.purge(element);
        await Plotly.react(element, figure.data, layout, {
          responsive: true, displaylogo: false, scrollZoom: false,
          modeBarButtonsToRemove: ['lasso2d', 'select2d'],
          toImageButtonOptions: { format: 'png', filename: 'clinanalytics-graphique', scale: 2 },
        });
        if (cancelled) { Plotly.purge(element); return; }
        const observer = new ResizeObserver(() => {
          if (element.clientWidth > 0) {
            try { Plotly.Plots.resize(element); } catch { /* zero-width hidden container */ }
          }
        });
        observer.observe(element);
        cleanup = () => { observer.disconnect(); Plotly.purge(element); };
        setLoading(false);
      } catch {
        if (!cancelled) { setError(true); setLoading(false); }
      }
    })();
    return () => { cancelled = true; cleanup?.(); };
  }, [chart]);

  return (
    <section className="chart-card" aria-label={chart.title}>
      <div className="chart-heading">
        <ChartNoAxesCombined size={19} aria-hidden="true" />
        <h3>{chart.title}</h3>
      </div>
      {loading && <p className="chart-loading"><LoaderCircle size={15} className="spin" /> Chargement du graphique…</p>}
      {error && <p className="notice"><Info size={16} /> Graphique indisponible. Les données restent consultables dans le tableau.</p>}
      <div ref={container} className="plot-area" aria-label={chart.title} style={error ? { display: 'none' } : undefined} />
      {chart.scope_notice && <div className="notice"><Info size={16} /><span>{chart.scope_notice}</span></div>}
    </section>
  );
}
