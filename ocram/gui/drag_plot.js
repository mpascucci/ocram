// A plot drawn in Python (an SVG string) with lines to drag sideways (up and down with data-vertical): each <g data-drag="key"
// data-value="v" data-min="a" data-max="b"> follows the pointer between its limits (in the units of the
// axis: the SVG's data-x0 / data-x1 are the pixels of 0 and of data-top), its value shown beside it;
// when released, the event "moved" gives {key, value}, and Python draws the plot again.
// With data-normal on the SVG, the axis is in standard deviations (0 to data-top, centred) and the
// value shown and given is the cumulative percentile of the normal distribution there.
const erf = (x) => {   // Abramowitz and Stegun 7.1.26
  const s = Math.sign(x), a = Math.abs(x), t = 1 / (1 + 0.3275911 * a);
  const y = 1 - ((((1.061405429 * t - 1.453152027) * t + 1.421413741) * t - 0.284496736) * t + 0.254829592)
    * t * Math.exp(-a * a);
  return s * y;
};

export default {
  template: `<div v-html="svg" @pointerdown="down" style="touch-action: none"></div>`,
  props: { svg: String },
  methods: {
    down(e) {
      const group = e.target.closest("[data-drag]");
      const svg = this.$el.querySelector("svg");
      if (!group || !svg) return;
      e.preventDefault();
      // vertical (data-vertical): the pixels of 0 and of data-top are data-y0 (bottom) and data-y1 (top)
      const vertical = "vertical" in svg.dataset;
      const x0 = +(vertical ? svg.dataset.y0 : svg.dataset.x0), x1 = +(vertical ? svg.dataset.y1 : svg.dataset.x1);
      const top = +svg.dataset.top, bottom = +(svg.dataset.bottom || 0);   // the axis from data-bottom (0) to data-top
      const span = top - bottom;
      const normal = "normal" in svg.dataset;
      // limits in whole percents (the neighbours' values are given with a 0.1 margin); the curve's: as given
      const lo = normal ? +group.dataset.min : Math.ceil(+group.dataset.min);
      const hi = normal ? +group.dataset.max : Math.floor(+group.dataset.max);
      const start = +group.dataset.value;
      const toPx = (v) => x0 + (x1 - x0) * (v - bottom) / span;
      const shown = (v) => normal ? 50 * (1 + erf((v - top / 2) / Math.SQRT2)) : v;
      const point = svg.createSVGPoint();
      const at = (ev) => {   // the pointer, in the units of the axis
        point.x = ev.clientX; point.y = ev.clientY;
        const p = point.matrixTransform(svg.getScreenCTM().inverse());
        return Math.min(hi, Math.max(lo, bottom + ((vertical ? p.y : p.x) - x0) / (x1 - x0) * span));
      };
      const tip = document.createElementNS("http://www.w3.org/2000/svg", "text");
      tip.setAttribute("font-size", "11"); tip.setAttribute("font-weight", "bold");
      tip.setAttribute("fill", "#c62828");
      if (vertical) tip.setAttribute("x", 2); else tip.setAttribute("y", 12);
      svg.appendChild(tip);
      let raw = start, value = Math.round(shown(start) * 10) / 10;
      const first = value;
      const move = (ev) => {
        raw = normal ? at(ev) : Math.round(at(ev));   // whole percents
        value = Math.round(shown(raw) * 10) / 10;
        const shift = toPx(raw) - toPx(start);
        group.setAttribute("transform", vertical ? `translate(0, ${shift})` : `translate(${shift}, 0)`);
        if (vertical) tip.setAttribute("y", toPx(raw) - 4); else tip.setAttribute("x", toPx(raw) + 4);
        tip.textContent = `${value}%`;
      };
      const up = () => {
        window.removeEventListener("pointermove", move);
        window.removeEventListener("pointerup", up);
        tip.remove();
        if (value !== first) this.$emit("moved", { key: group.dataset.drag, value });
      };
      window.addEventListener("pointermove", move);
      window.addEventListener("pointerup", up);
      move(e);
    },
  },
};
