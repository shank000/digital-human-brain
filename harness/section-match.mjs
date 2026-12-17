// dsh-world 0.8.11, MIT. See licenses/dsh-world.txt. Regenerate with node scripts/learning_assets.mjs.

// harness/node_modules/dsh-world/lib/memoryMatch.js
function sections(text, title) {
  const units = [];
  let start = 0;
  for (const heading of text.matchAll(/^#{1,6} /gm)) {
    if (heading.index > start)
      units.push({ text: text.slice(start, heading.index), offset: start });
    start = heading.index;
  }
  units.push({ text: text.slice(start), offset: start });
  return title === void 0 ? units : units.map((unit) => ({ ...unit, title }));
}
function bestMatch(units, terms) {
  let best = { hits: 0, missing: [...terms], at: 0 }, inText = false;
  for (const unit of units) {
    const found = terms.filter((term) => unit.text.includes(term) || !!unit.title?.includes(term));
    const positions = found.map((term) => unit.text.indexOf(term)).filter((at) => at >= 0);
    if (!found.length || found.length < best.hits || found.length === best.hits && (inText || !positions.length))
      continue;
    best = { hits: found.length, missing: terms.filter((term) => !found.includes(term)), at: unit.offset + (positions.length ? Math.min(...positions) : 0) };
    inText = positions.length > 0;
    if (best.hits === terms.length && inText)
      break;
  }
  return best;
}
export {
  bestMatch,
  sections
};
