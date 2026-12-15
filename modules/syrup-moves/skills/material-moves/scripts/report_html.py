"""Render the material-move projection as a self-contained, private report."""

from html import escape
import json

from move_calc import ESTIMATED_UNITS, FACT_KINDS


FACT_LABELS={'issuer':'company news','macro':'economic news','sector':'sector activity',
             'peer':'similar companies'}


STYLE="""
:root{font:16px/1.5 system-ui,sans-serif;color:#19212e;background:#f3f6f7}
body{max-width:1040px;margin:auto;padding:28px 20px 64px}
header{margin:1rem 0 2rem}h1{font-size:clamp(2rem,5vw,3.4rem);line-height:1.12;margin:.25em 0}
h2{font-size:1.45rem;margin:0 0 .5rem}h3{font-size:1.08rem;margin:1.35rem 0 .45rem}
p{margin:.5rem 0}a{color:#175489}small,.secondary{color:#4b5c69}
section{background:white;border:1px solid #cad5df;border-radius:12px;padding:20px;margin:1.25rem 0}
.move{font-size:1.25rem;color:#125760;font-weight:650}.scroll{overflow:auto}
table{width:100%;border-collapse:collapse;font-variant-numeric:tabular-nums}
td,th{padding:.5rem .7rem;border-bottom:1px solid #dfe6eb;text-align:left;vertical-align:top}
th{background:#edf3f4}canvas{width:100%;height:auto;display:block;margin:.8rem 0}
li{margin:.35em 0}.notice{border-left:3px solid #ab6e13;padding-left:.75rem}
"""


PLOT="""
for (const canvas of document.querySelectorAll('canvas[data-series]')) {
  const series = JSON.parse(canvas.dataset.series);
  const ctx = canvas.getContext('2d');
  const colors = ['#07686d', '#765099', '#a34e25'];
  const points = series.flatMap(s => s.points).filter(p => p[1] !== null);
  const left = 67, right = 24, top = 24, bottom = 58;
  const w = canvas.width - left - right, h = canvas.height - top - bottom;
  const xMax = Math.max(365, ...points.map(p => p[0]));
  const yMin = Math.floor(Math.min(95, ...points.map(p => p[1])) / 5) * 5;
  const yMax = Math.ceil(Math.max(105, ...points.map(p => p[1])) / 5) * 5;
  const px = value => left + w * value / xMax;
  const py = value => top + h * (yMax - value) / (yMax - yMin);
  ctx.font = '16px system-ui';
  for (let i = 0; i <= 4; i++) {
    const value = yMin + (yMax - yMin) * i / 4;
    ctx.strokeStyle = '#d8e2e7'; ctx.lineWidth = 1;
    ctx.beginPath(); ctx.moveTo(left, py(value)); ctx.lineTo(left + w, py(value)); ctx.stroke();
    ctx.fillStyle = '#4b5c69'; ctx.fillText(value.toFixed(1), 8, py(value) + 5);
  }
  for (const day of [0, 90, 180, 270, 365]) {
    ctx.fillStyle = '#4b5c69'; ctx.fillText(String(day), px(day) - 8, top + h + 24);
  }
  ctx.fillText('Days since the historical move', left, canvas.height - 11);
  series.forEach((item, i) => {
    ctx.strokeStyle = colors[i]; ctx.lineWidth = 3; ctx.beginPath();
    let open = false;
    for (const [day, value] of item.points) {
      if (value === null) { open = false; continue; }
      if (open) ctx.lineTo(px(day), py(value));
      else { ctx.moveTo(px(day), py(value)); open = true; }
    }
    ctx.stroke();
  });
}
"""


def table(columns,rows):
    heading=''.join('<th scope="col">'+escape(column)+'</th>' for column in columns)
    body=''.join('<tr>'+''.join('<td>'+str(cell)+'</td>' for cell in row)+'</tr>' for row in rows)
    return '<div class="scroll"><table><thead><tr>'+heading+'</tr></thead><tbody>'+body+'</tbody></table></div>'


def cited(url,label='Source'):
    return f'<a href="{escape(url,quote=True)}">{escape(label)}</a>'


def account(entries, *, opinions=False):
    if not entries:
        return '<p class="secondary">No verified source was available for this part.</p>'
    return '<ul>'+''.join(
        f'<li><strong>{escape(row["publisher" if opinions else "kind"].capitalize() if not opinions else row["publisher"])}</strong>'
        f' · {escape(row["observed_at"][:10])} · {escape(row["text"])} {cited(row["source"])}</li>'
        for row in entries)+'</ul>'


def comparison_chart(events):
    series=[{'session':event['session'],'points':[(point['days'],float(point['index']) if point['index'] is not None else None)
                                                for point in event['indexed_path']]} for event in events]
    packed=escape(json.dumps(series,separators=(',',':')),quote=True)
    colors=('teal','purple','orange')
    legend=' · '.join(f'{color.capitalize()} {event["session"]}' for color,event in zip(colors,events))
    return (f'<p class="secondary">{escape(legend)}. Each series starts at 100.</p>'
            f'<canvas width="900" height="370" aria-label="Indexed price paths for the selected historical events" '
            f'data-series="{packed}">Historical returns are listed in the table.</canvas>')


def instrument_report(row):
    title=escape(row['instrument_id'].split(':',1)[1])
    line='<section><h2>'+title+'</h2>'
    status=row['status']
    if status in ('closed','incomplete'):
        return line+'<p class="notice">'+escape(row['reason'])+'</p></section>'
    move=f"{float(row['move_pct']):+.4f}%"
    line+=(f'<p class="move">{move}</p><p>{escape(row["previous_session"])} '
           f'{escape(row["previous_close"])} to {escape(row["session"])} '
           f'{escape(row["latest_close"])} {escape(row["currency"])}. '
           f'Split-adjusted closing prices. {cited(row["source"])}</p>')
    if status=='within_threshold':
        return line+'<p>Within the 5% reporting threshold.</p></section>'
    facts=row['facts']
    verified_kinds={fact['kind'] for fact in facts}
    missing=[FACT_LABELS[kind] for kind in FACT_KINDS if kind not in verified_kinds]
    line+='<h3>What changed at the same time</h3>'
    if missing:
        line+='<p class="notice">No verified evidence on '+', '.join(missing)+'.</p>'
    if facts:
        line+=account(facts)
    line+='<h3>What sources said</h3>'+account(row['opinions'],opinions=True)
    line+='<h3>Similar moves and what followed</h3>'
    events=row['comparisons']
    if len(events)<3:
        line+=f'<p class="notice">The available history supports {len(events)} of 3 comparisons.</p>'
    if events:
        line+=comparison_chart(events)
        outcomes=[]
        for event in events:
            for result in event['returns']:
                value=(result['return_pct']+'%' if result['status']=='observed'
                       else 'Not yet due' if result['status']=='pending' else 'Close unavailable')
                outcomes.append((escape(event['session']),escape(event['move_pct']+'%'),result['months'],
                                 escape(result['target']),escape(result['session'] or '—'),escape(value),cited(event['source'])))
        line+=table(('Event','Move','Months','Target','Exchange session','Return','Evidence'),outcomes)
    return line+'</section>'


def exchange_rate_evidence(fx):
    if fx is None:
        return ''
    note=cited(fx['source'],fx['provider'])
    rows=[(escape(day),escape(currency),escape(value))
          for day,rates in sorted(fx['rates'].items()) for currency,value in sorted(rates.items())]
    if not rows:
        return '<p>No same-date reference rates were available. '+note+'.</p>'
    return ('<p>Currency conversions use dated indicative reference rates. '+note+'.</p>'
            +table(('Date','Currency','Units per euro'),rows))


def risk_report(risk):
    exchange_rates=exchange_rate_evidence(risk.get('fx'))
    if risk['status']!='observed':
        reason=escape(risk['reason'])
        coverage=risk.get('coverage',[])
        detail=''.join(f'<p>{label} valuation covers {row["valued"]} positions.'
                       f'{escape(" Missing " + ", ".join(row["missing"]) + "." if row["missing"] else "")}</p>'
                       for label,row in zip(('Previous','Current'),coverage))
        return '<section><h2>Portfolio exposure</h2><p class="notice">'+reason+'</p>'+detail+exchange_rates+'</section>'
    estimated=risk.get('basis')==ESTIMATED_UNITS
    rows=[(escape('Listing currency' if estimated and row['dimension']=='currency' else row['dimension'].capitalize()),
           escape(row['name']),escape(row['previous_pct']+'%'),
           escape(row['current_pct']+'%'),escape(row['change_pp'])) for row in risk['exposures']]
    links=' · '.join(cited(link,label) for label,link in zip(('Previous valuation','Current valuation'),risk['sources']) if link)
    note=''
    if estimated:
        links=' · '.join(cited(position['source'],position['instrument_id']) for position in risk['position_inputs'])
        note=('<p class="notice">Estimated allocation changes. Both closes use your saved share counts. '
              'The estimate excludes trades between the closes. Sector breakdown is unavailable.</p>')
    return ('<section><h2>Portfolio exposure</h2>'+note+
            f'<p>{escape(risk["as_of"][0][:10])} to {escape(risk["as_of"][1][:10])}, '
            f'with position values in {escape(risk["currency"])}. {links}</p>'
            +table(('Exposure','Category','Previous','Current','Change in points'),rows)+exchange_rates+'</section>')


def html_report(result,preview):
    label='Historical replay' if result['mode']=='historical_replay' else 'Completed trading session'
    if result.get('synthetic'):
        label='Synthetic replay'
    body=''.join(instrument_report(row) for row in result['results'])
    return ('<!doctype html><html lang="en"><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width, initial-scale=1">'
            '<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; style-src \'unsafe-inline\'; script-src \'unsafe-inline\'">'
            '<title>Portfolio move report</title><style>'+STYLE+'</style></head><body>'
            f'<header><p class="secondary">{label} · {escape(result["local_date"])} · {escape(result["zone"])}</p>'
            f'<h1>Portfolio move report</h1><p>{escape(preview)}</p></header>'
            +body+risk_report(result['risk'])+f'<script>{PLOT}</script></body></html>\n')
