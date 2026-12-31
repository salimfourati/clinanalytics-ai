declare module 'plotly.js-cartesian-dist-min' {
  interface PlotlyApi {
    react(element: HTMLElement, data: Record<string, unknown>[], layout: Record<string, unknown>, config: Record<string, unknown>): Promise<unknown>;
    purge(element: HTMLElement): void;
    Plots: { resize(element: HTMLElement): void };
  }
  const Plotly: PlotlyApi;
  export default Plotly;
}
