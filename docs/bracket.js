const LOGO_DIR = "assets/logos";

let teamsMeta = {};
let odds = {};

function logoPath(team) {
  return `${LOGO_DIR}/${team}.png`;
}

function pct(p) {
  if (p === null || p === undefined || p <= 0) return "—";
  if (p < 0.005) return "<1%";
  if (p > 0.995) return ">99%";
  return `${Math.round(p * 100)}%`;
}

function heat(p) {
  return `background: rgba(255, 212, 0, ${(Math.min(1, p) * 0.28).toFixed(3)})`;
}

function teamRow(team, seed, prob, { isOut = false, isBye = false, score = null } = {}) {
  const color = teamsMeta[team]?.color || "transparent";
  const seedOdds = seed ? odds[team]?.seed_probs?.[seed - 1] : null;
  const title = seedOdds != null ? `${teamsMeta[team]?.name}: ${pct(seedOdds)} chance of being the ${seed} seed` : "";
  let probHtml = `<span class="bk-prob is-bye">BYE</span>`;
  if (score !== null) {
    probHtml = `<span class="bk-score">${score}</span>`;
  } else if (!isBye) {
    const cls = isOut ? "" : prob >= 0.6 ? "value-lime" : "value-cyan";
    probHtml = `<span class="bk-prob ${cls}">${Math.round(prob * 100)}%</span>`;
  }
  return `
    <div class="bk-team${isOut ? " is-out" : ""}" style="--team:${color}" title="${title}">
      <span class="bk-seed">${seed ?? ""}</span>
      <img class="bk-logo" src="${logoPath(team)}" alt="" onerror="this.style.visibility='hidden'">
      <span class="bk-name"><span class="bk-abbr">${team}</span>
      <span class="bk-rec">${odds[team]?.record ?? ""}</span></span>
      ${probHtml}
    </div>`;
}

function gameCard(game) {
  const label = game.final
    ? `Final: ${game.home} ${game.home_score}, ${game.away} ${game.away_score}. ${game.winner} advances.`
    : `${game.home} vs ${game.away}: ${game.home} ${Math.round(game.p_home * 100)}%, ` +
      `${game.away} ${Math.round((1 - game.p_home) * 100)}%. Projected winner ${game.winner}.`;
  return `
    <div class="bk-game${game.final ? " is-final" : ""}" role="group" aria-label="${label}">
      ${game.final ? `<span class="bk-final-tag">Final</span>` : ""}
      ${teamRow(game.home, game.home_seed, game.p_home, { isOut: game.winner !== game.home, score: game.final ? game.home_score : null })}
      ${teamRow(game.away, game.away_seed, 1 - game.p_home, { isOut: game.winner !== game.away, score: game.final ? game.away_score : null })}
    </div>`;
}

function round(title, gamesHtml) {
  return `
    <div class="bk-round">
      <div class="bk-round-title">${title}</div>
      <div class="bk-round-games">${gamesHtml}</div>
    </div>`;
}

function confBlock(conf, data) {
  const c = data.conferences[conf];
  const top = c.seeds[0].team;
  const [wildCard, divisional, championship] = c.rounds;
  const bye = `
    <div class="bk-game" role="group" aria-label="${top}, 1 seed, first-round bye">
      ${teamRow(top, 1, null, { isBye: true })}
    </div>`;
  return `
    <div class="conf-block is-${conf.toLowerCase()}">
      <h3>${conf}</h3>
      <div class="conf-bracket">
        ${round("Wild Card", bye + wildCard.games.map(gameCard).join(""))}
        ${round("Divisional", divisional.games.map(gameCard).join(""))}
        ${round("Conf. Championship", championship.games.map(gameCard).join(""))}
      </div>
    </div>`;
}

function superBowlBlock(data) {
  const sb = data.super_bowl;
  const seedOf = (conf, team) => data.conferences[conf].seeds.find((s) => s.team === team)?.seed;
  const champ = sb.winner;
  const label = sb.final
    ? `Super Bowl final: ${sb.afc} ${sb.afc_score}, ${sb.nfc} ${sb.nfc_score}. ${champ} wins.`
    : `Super Bowl: ${sb.afc} ${Math.round(sb.p_afc * 100)}%, ${sb.nfc} ${Math.round((1 - sb.p_afc) * 100)}%.`;
  const caption = sb.final
    ? `Super Bowl champion &middot; ${Math.max(sb.afc_score, sb.nfc_score)}–${Math.min(sb.afc_score, sb.nfc_score)}`
    : `Projected champion &middot; ${pct(odds[champ].super_bowl)} to actually win it`;
  return `
    <div class="sb-block">
      <h3>SUPER BOWL</h3>
      <div class="bk-game${sb.final ? " is-final" : ""}" role="group" aria-label="${label}">
        ${sb.final ? `<span class="bk-final-tag">Final</span>` : ""}
        ${teamRow(sb.afc, seedOf("AFC", sb.afc), sb.p_afc, { isOut: champ !== sb.afc, score: sb.final ? sb.afc_score : null })}
        ${teamRow(sb.nfc, seedOf("NFC", sb.nfc), 1 - sb.p_afc, { isOut: champ !== sb.nfc, score: sb.final ? sb.nfc_score : null })}
      </div>
      <div class="sb-champ${sb.final ? " is-champion" : ""}" style="--team:${teamsMeta[champ]?.color || "var(--accent)"}">
        <img src="${logoPath(champ)}" alt="">
        <span class="sb-champ-name">${teamsMeta[champ]?.name ?? champ}</span>
        <span class="sb-champ-odds">${caption}</span>
      </div>
    </div>`;
}

function exactLabel(p, nSims) {
  if (p <= 0) return `under ${(100 / nSims).toFixed(2)}%`;
  return `${(p * 100).toFixed(2)}%`;
}

// Checkpoint labels from the simulation ("Wk 5", "WC", "Now"...) as the picker shows them.
// Each checkpoint is the picture entering that week, before its games were played.
function checkpointName(label) {
  const week = /^Wk (\d+)$/.exec(label);
  if (week) return `Before Week ${week[1]}`;
  const rounds = { WC: "Wild Card round", DIV: "Divisional round", CONF: "Conference games", SB: "Super Bowl" };
  if (rounds[label]) return `Before the ${rounds[label]}`;
  return label === "Final" ? "Final" : "Latest results";
}

const TITLES = { regular: "Projected Playoff Bracket", playoffs: "Playoff Bracket", complete: "Final Playoff Bracket" };
const ODDS_INTROS = {
  regular: "The bracket above is one likely path. This is the full distribution — how often each team reached each round across every simulated season. The dashed line marks the playoff cut in the projected seeding.",
  playoffs: "Every team's chances from 10,000 simulations of the rest of the bracket, with games already played locked in. The dashed line marks the playoff field.",
  complete: "How far every team got. The dashed line marks the playoff field.",
};

function renderIntro(data) {
  document.getElementById("bracket-meta").textContent = `${data.n_sims.toLocaleString()} sims · ${checkpointName(data.as_of).toLowerCase()}`;
  document.getElementById("bracket-title").textContent = TITLES[data.phase] || TITLES.regular;
  document.getElementById("odds-intro").textContent = ODDS_INTROS[data.phase] || ODDS_INTROS.regular;
  const intro = document.getElementById("bracket-intro");
  if (data.phase === "complete") {
    intro.innerHTML = `The season is over: these are the real playoff results, scores and all. The ` +
      `<a href="#odds-section">table below</a> shows how far every team got.`;
    return;
  }
  if (data.phase === "playoffs") {
    intro.innerHTML = `The playoffs are on. Seeds are final, games already played show their real score, and every ` +
      `round still to come is the model's favorite advancing. Percentages are each matchup's win probability; the ` +
      `<a href="#odds-section">odds table</a> below has every remaining team's chances from 10,000 simulations of the rest of the bracket.`;
    return;
  }
  const afc = exactLabel(data.conferences.AFC.exact_seeding_prob, data.n_sims);
  const nfc = exactLabel(data.conferences.NFC.exact_seeding_prob, data.n_sims);
  intro.innerHTML =
    `The single likeliest bracket: the most likely winner of each division takes seeds 1–4, the likeliest wild cards ` +
    `take 5–7, and in every game the model's favorite advances. Percentages are each matchup's win probability; ` +
    `each team's odds of landing its seed are in the table below. Chance this exact seeding happens: ` +
    `<strong>${exactLabel(data.exact_bracket_prob, data.n_sims)}</strong> for the whole field ` +
    `(AFC ${afc}, NFC ${nfc}) — which is exactly why the <a href="#odds-section">odds table</a> below is the real answer.`;
}

function oddsTable(conf, data) {
  const seeded = data.conferences[conf].seeds.map((s) => s.team);
  const rest = Object.entries(odds)
    .filter(([team, o]) => o.conf === conf && !seeded.includes(team))
    .sort((a, b) => b[1].playoff - a[1].playoff)
    .map(([team]) => team);
  const order = [...seeded, ...rest];

  const cols = [
    ["playoff", "Playoffs"],
    ["divisional", "Div Rd"],
    ["conf_game", "Conf Gm"],
    ["conf_title", "Reach SB"],
    ["super_bowl", "Win SB"],
  ];

  const rows = order.map((team, i) => {
    const o = odds[team];
    const seed = i < seeded.length ? i + 1 : null;
    const seedCell = seed ? `<td>${seed}</td><td>${pct(o.seed_probs[seed - 1])}</td>` : `<td class="muted-cell">—</td><td class="muted-cell">—</td>`;
    return `
      <tr${i === seeded.length - 1 ? ' class="is-cutline"' : ""}>
        <td class="team-col">
          <span class="team-cell">
            <img src="${logoPath(team)}" alt="" onerror="this.style.visibility='hidden'">${team}
          </span>
        </td>
        <td>${o.record}</td>
        <td>${o.proj_wins.toFixed(1)}</td>
        ${seedCell}
        ${cols.map(([key]) => `<td style="${heat(o[key])}">${pct(o[key])}</td>`).join("")}
      </tr>`;
  });

  return `
    <div>
      <h3>${conf}</h3>
      <div class="table-scroll">
        <table class="odds-table">
          <thead>
            <tr>
              <th class="team-col" scope="col">Team</th>
              <th scope="col">Rec</th>
              <th scope="col" title="Projected wins, averaged across all simulations">Proj W</th>
              <th scope="col">Seed</th>
              <th scope="col" title="Chance of landing exactly this seed">Seed odds</th>
              ${cols.map(([, label]) => `<th scope="col">${label}</th>`).join("")}
            </tr>
          </thead>
          <tbody>${rows.join("")}</tbody>
        </table>
      </div>
    </div>`;
}

function renderBracket(data) {
  teamsMeta = data.teams;
  odds = data.odds;
  renderIntro(data);
  document.getElementById("bracket").innerHTML =
    confBlock("AFC", data) + superBowlBlock(data) + confBlock("NFC", data);
  document.getElementById("odds-grid").innerHTML = oddsTable("AFC", data) + oddsTable("NFC", data);
}

async function fetchJson(url) {
  const res = await fetch(url, { cache: "no-store" });
  if (!res.ok) throw new Error(`HTTP ${res.status}`);
  return res.json();
}

// The week picker: bracket.json is the latest checkpoint plus the list of every earlier one,
// each saved as its own file and fetched only when picked.
function setupPicker(history, latest) {
  const select = document.getElementById("bracket-week");
  const prev = document.getElementById("bracket-prev");
  const next = document.getElementById("bracket-next");
  const last = history.length - 1;
  select.innerHTML = history.map((h, i) => `<option value="${i}"${i === last ? " selected" : ""}>${checkpointName(h.label)}</option>`).join("");

  const show = async (i) => {
    select.value = String(i);
    prev.disabled = i === 0;
    next.disabled = i === last;
    const bracket = document.getElementById("bracket");
    bracket.classList.add("is-refreshing");
    try {
      renderBracket(i === last ? latest : await fetchJson(`data/brackets/${history[i].file}`));
    } catch (err) {
      console.error(err);
      document.getElementById("bracket-intro").textContent = "Couldn't load that week's bracket.";
    } finally {
      bracket.classList.remove("is-refreshing");
    }
  };
  select.addEventListener("change", () => show(Number(select.value)));
  prev.addEventListener("click", () => show(Number(select.value) - 1));
  next.addEventListener("click", () => show(Number(select.value) + 1));
  prev.disabled = last === 0;
  next.disabled = true;
  document.querySelector(".bracket-controls").hidden = last === 0;
}

async function loadBracket() {
  const data = await fetchJson("data/bracket.json");
  renderBracket(data);
  if (data.history?.length) setupPicker(data.history, data);
}

loadBracket().catch((err) => {
  console.error(err);
  document.getElementById("bracket-intro").textContent =
    "Couldn't load the playoff simulation — it's generated by the weekly update and may not exist yet.";
});
