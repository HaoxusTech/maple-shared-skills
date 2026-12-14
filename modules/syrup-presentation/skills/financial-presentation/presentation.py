"""Render a saved Syrup projection. Charts and tables use the same source rows."""

import argparse
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from html import escape
import json
import re
import sys
from urllib.parse import parse_qsl, urlsplit


SCHEMA='syrup-move-report/v1'
MAX_REPORT=8*1024*1024
VIEWS={'portfolio':'Portfolio allocation','moves':'Holding moves','history':'Historical comparisons'}


def label(value):
    if not isinstance(value,str) or not value.strip():
        raise ValueError('The report has a missing label.')
    return ' '.join(value.split())


def number(value, *, limit=None):
    if not isinstance(value,str) or not re.fullmatch(r'-?[0-9]{1,16}(?:\.[0-9]{1,16})?',value):
        raise ValueError('The report contains an invalid chart value.')
    result=Decimal(value)
    if limit is not None and abs(result)>limit:
        raise ValueError('The report contains a chart value outside its supported scale.')
    return result


def percent(value, *, signed=False):
    display=format(value,'f')
    if '.' in display:
        display=display.rstrip('0').rstrip('.')
    if value==0:
        display='0'
    return ('+' if signed and value>0 else '')+display+'%'


def public_link(value):
    if not isinstance(value,str) or len(value)>2048 or any(char.isspace() or char in '<>\\' for char in value):
        raise ValueError('The report contains an invalid source link.')
    url=urlsplit(value)
    if url.scheme!='https' or not url.hostname or url.username is not None or url.password is not None:
        raise ValueError('The report contains an invalid source link.')
    if any(key.casefold() in ('apikey','api_key','access_token','token','signature','key')
           for key,_ in parse_qsl(url.query,keep_blank_values=True)):
        raise ValueError('A source link may not include credentials.')
    return value


@dataclass
class Panel:
    title: str
    headers: tuple[str,...]
    rows: list
    notes: list[str]=field(default_factory=list)
    bars: list=field(default_factory=list)
    signed: bool=False
    series: list=field(default_factory=list)


class References:
    def __init__(self):
        self.links={}

    def cite(self,*urls):
        keys=[]
        for url in urls:
            if url is None: continue
            clean=public_link(url)
            if clean not in self.links:
                self.links[clean]=len(self.links)+1
            key='['+str(self.links[clean])+']'
            if key not in keys:
                keys.append(key)
        return ' '.join(keys) or '—'


def allocation(report,refs,dimension):
    risk=report['risk']
    estimated=risk.get('basis')=='recorded_units_at_both_closes'
    category='Listing currency' if estimated and dimension=='currency' else 'Category'
    panel=Panel('Current allocation',(category,'Previous','Current','Change','Evidence'),[])
    status=risk['status']
    fx=risk.get('fx') if estimated else None
    fx_source=fx['source'] if fx else None
    if status not in ('observed','partial','unavailable'):
        raise ValueError('The portfolio coverage status is unsupported.')
    if status!='observed':
        panel.notes.append(label(risk['reason']))
        for date,coverage in zip(risk.get('as_of',[]),risk.get('coverage',[])):
            missing=', '.join(label(name) for name in coverage['missing'])
            panel.notes.append(f'{label(date[:10])} · {int(coverage["valued"])} positions valued'
                               +(f' · Missing {missing}' if missing else ''))
        if fx:
            panel.notes.append(f'Dated reference rates from {label(fx["provider"])} {refs.cite(fx_source)}.')
        return [panel],panel.notes[0]
    positions=[(number(row['current_pct'],limit=100),row) for row in risk['exposures'] if row['dimension']==dimension]
    positions.sort(key=lambda item:(-item[0],label(item[1]['name'])))
    if not positions:
        if estimated and dimension=='sector':
            return [],'Sector breakdown is unavailable for this estimate.'
        panel.notes.append('No allocation values are available for this grouping.')
        return [panel],panel.notes[0]
    if len({row['name'] for _,row in positions})!=len(positions):
        raise ValueError('The report contains duplicate allocation categories.')
    sources=risk.get('sources',[])
    if estimated:
        holding_sources={item['instrument_id']:item['source'] for item in risk['position_inputs']}
        sources=[*sorted(set(holding_sources.values())),fx_source]
    for current,row in positions:
        before=number(row['previous_pct'],limit=100)
        change=number(row['change_pp'],limit=100)
        if before<0 or current<0:
            raise ValueError('Allocation weights cannot be negative.')
        name=label(row['name'])
        citations=(refs.cite(holding_sources[row['name']],fx_source) if estimated and dimension=='holding'
                   else refs.cite(*sources))
        panel.rows.append((name,percent(before),percent(current),percent(change,signed=True)[:-1]+' pp',citations))
        panel.bars.append((name,current,percent(current)))
    currency=label(risk['currency'])
    earlier,later=risk['as_of']
    qualifier='estimated allocation' if estimated else 'allocation'
    if estimated:
        panel.notes.append('Estimates use the same saved share counts at both closes. Sector breakdown is unavailable.')
        if fx:
            panel.notes.append(f'Currency conversions use dated reference rates from {label(fx["provider"])} {refs.cite(fx_source)}.')
    panel.notes.append(f'Valuation in {currency} · {label(earlier[:10])} to {label(later[:10])} · Full coverage')
    name,largest,value=panel.bars[0]
    tied=sum(weight==largest for _,weight,_ in panel.bars)
    if tied>1:
        groups={'holding':'holdings','sector':'sectors','currency':'currencies'}
        return [panel],f'{tied} {groups[dimension]} share the largest {qualifier} at {value} as of {label(later[:10])}.'
    if len(name)>180:
        name=name[:179]+'…'
    return [panel],f'{name} is the largest {qualifier} at {value} as of {label(later[:10])}.'


def report_moves(report,refs):
    panel=Panel('Completed-session changes',('Holding','Prior close','Latest close','Change','Evidence'),[],signed=True)
    incomplete=0
    material=[]
    for item in sorted(report['results'],key=lambda row:row['instrument_id']):
        name=label(item['instrument_id'])
        status=item['status']
        if status in ('closed','incomplete'):
            panel.rows.append((name,'—','—',label(item['reason']),refs.cite(item.get('calendar_source'))))
            incomplete+=status=='incomplete'
            continue
        if status not in ('material','within_threshold'):
            raise ValueError('A holding has an unsupported move status.')
        move=number(item['move_pct'])
        currency=label(item['currency'])
        evidence=refs.cite(item['source'],item.get('calendar_source'))
        panel.bars.append((name,move,percent(move,signed=True)))
        if status=='material':
            material.append((name,move))
        panel.rows.append((name,f'{label(item["previous_close"])} {currency} · {label(item["previous_session"])}',
                          f'{label(item["latest_close"])} {currency} · {label(item["session"])}',percent(move,signed=True),evidence))
    panel.notes.append('Session changes use split-adjusted closing prices.')
    summary=f'{len(panel.bars)} holdings have completed-session changes.'
    if material:
        name,move=max(material,key=lambda row:abs(row[1]))
        summary=f'{name} had the largest reported move at {percent(move,signed=True)}.'
    elif not panel.bars:
        summary='There are no comparable completed-session changes in this report.'
    if incomplete:
        summary+=f' Data was incomplete for {incomplete} holdings.'
    return [panel],summary


def history(report,refs):
    panels=[]
    comparison_count=0
    for item in sorted(report['results'],key=lambda row:row['instrument_id']):
        if item['status']!='material': continue
        name=label(item['instrument_id'])
        panel=Panel(name,('Event date','Original move','Months','Target','Observed','Return','Evidence'),[])
        events=sorted(item['comparisons'],key=lambda event:event['session'],reverse=True)
        if len({item['session'] for item in events})!=len(events) or len(events)>3:
            raise ValueError('The report has invalid historical comparisons.')
        comparison_count+=len(events)
        for event in events:
            day=label(event['session'])
            points=sorted(event.get('indexed_path',[]),key=lambda point:point['days'])
            series=[]
            for point in points:
                offset=point['days']
                if (type(offset) is not int or not 0<=offset<=380
                        or series and offset<=series[-1][0]):
                    raise ValueError('The report contains an invalid indexed path.')
                value=None if point['index'] is None else number(point['index'])
                series.append((offset,value))
            if series and series[0]!=(0,Decimal(100)):
                raise ValueError('Every comparison must start at an index of 100.')
            if series:
                panel.series.append((day,series))
            else:
                panel.notes.append(f'No daily price path is available for {day}.')
            horizons=sorted(event['returns'],key=lambda row:row['months'])
            if [row['months'] for row in horizons]!=[1,6,12]:
                raise ValueError('The report has invalid comparison horizons.')
            evidence=refs.cite(event['source'])
            original=percent(number(event['move_pct']),signed=True)
            for row in horizons:
                status=row['status']
                if status not in ('observed','pending','missing_close'):
                    raise ValueError('The report has an unsupported return status.')
                observed=label(row['session']) if row['session'] is not None else '—'
                outcome=(percent(number(row['return_pct']),signed=True) if status=='observed'
                         else 'Not yet due' if status=='pending' else 'Price unavailable')
                panel.rows.append((day,original,str(row['months']),label(row['target']),observed,outcome,evidence))
        if len(events)<3:
            panel.notes.append(f'{len(events)} of 3 comparisons available.')
        if panel.series:
            panel.notes.append('Each price path starts at 100 on the event date.')
        panels.append(panel)
    if not comparison_count:
        return panels,'No historical comparisons are available in this report.'
    noun='comparison' if comparison_count==1 else 'comparisons'
    return panels,f'{comparison_count} historical {noun} in this report.'


def present(report,view,dimension):
    if not isinstance(report,dict) or report.get('schema')!=SCHEMA:
        raise ValueError('This presentation requires a syrup-move-report/v1 report.')
    refs=References()
    panels,summary=(allocation(report,refs,dimension) if view=='portfolio' else
                    report_moves(report,refs) if view=='moves' else history(report,refs))
    if report.get('synthetic') is True:
        summary='Synthetic replay. '+summary
    elif report.get('mode')=='historical_replay':
        summary='Historical replay. '+summary
    elif report.get('amends'):
        summary='Updated 08:00 report. '+summary
    return panels,summary,refs


STYLE="""
*{box-sizing:border-box}
body{margin:0 auto;padding:clamp(16px,4vw,36px);max-width:1060px;background:#f5f7f9;
color:#162d3b;font:16px/1.55 system-ui,sans-serif}
h1{font-size:clamp(1.9rem,6vw,3.1rem);letter-spacing:-.04em;line-height:1.08;margin:.25em 0}
h2{font-size:1.25rem;margin:0 0 .65em}p{margin:.65em 0}
header{padding:12px 0 20px}.caption,.note{color:#405b66}
section{background:#fff;border:1px solid #d5dfe5;border-radius:12px;padding:clamp(12px,3vw,25px);margin:0 0 16px}
a{color:#165778;overflow-wrap:anywhere}.data{overflow:auto;margin-top:1rem}
table{border-collapse:collapse;width:100%;font-variant-numeric:tabular-nums}
td,th{text-align:left;vertical-align:top;padding:9px 10px;border-bottom:1px solid #dbe5e8}th{background:#eff5f7}
td:first-child{overflow-wrap:anywhere;min-width:145px;max-width:260px}
.barlabel{display:flex;justify-content:space-between;gap:12px;margin:.5rem 0 .2rem;overflow-wrap:anywhere}
.barlabel strong{flex-shrink:0}
.track{height:12px;background:#eef3f5;border-radius:4px;position:relative;overflow:hidden}
.track.signed:after{content:'';position:absolute;left:50%;top:0;bottom:0;width:1px;background:#173746}
.bar{background:#12677a;position:absolute;height:100%;border-radius:3px}
.bar.negative{background:#a84c2e}.axis{display:flex;justify-content:space-between;color:#405b66;font-size:.85rem;margin-top:.2rem}
canvas{display:block;width:100%;height:clamp(235px,43vw,350px);margin:.75rem 0}
.legend{font-size:.87rem}.legend span{display:inline-block;margin-right:1.1rem}
@media(max-width:560px){
  .data table,.data tbody,.data tr{display:block}
  .data thead{position:absolute;width:1px;height:1px;clip-path:inset(50%);overflow:hidden;white-space:nowrap}
  .data tr{padding:.55rem 0;border-bottom:1px solid #dbe5e8}
  .data td,.data td:first-child{display:grid;grid-template-columns:minmax(94px,40%) minmax(0,1fr);
  gap:.6rem;padding:.16rem 0;border:0;min-width:0;max-width:none;overflow-wrap:anywhere}
  .data td::before{content:attr(data-label);font-weight:600;color:#405b66}
}
"""


PLOT="""
for (const chart of document.querySelectorAll('canvas[data-series]')) {
  const series = JSON.parse(chart.dataset.series);
  const colors = ['#12677a','#763c93','#a84c2e'];
  const patterns = [[],[12,6],[3,5]];
  const all = series.flatMap(series => series.points).filter(point => point[1] !== null);
  const min = Math.floor(Math.min(...all.map(p => p[1]),95) / 5) * 5;
  const max = Math.ceil(Math.max(...all.map(p => p[1]),105) / 5) * 5;
  const days = Math.max(365,...all.map(p => p[0]));
  function draw() {
    const width=chart.clientWidth, height=chart.clientHeight;
    if (!width || !height) return;
    const ratio=window.devicePixelRatio || 1;
    chart.width=Math.round(width*ratio); chart.height=Math.round(height*ratio);
    const ctx=chart.getContext('2d');
    ctx.setTransform(ratio,0,0,ratio,0,0);
    const compact=width<530, left=compact?40:65;
    const x=day=>left+day/days*(width-left-24);
    const y=value=>18+(max-value)/(max-min)*(height-58);
    ctx.font=(compact?'12':'15')+'px system-ui';
    for (const value of new Set([min,(min+100)/2,100,(100+max)/2,max])) {
      ctx.fillStyle='#405b66';ctx.fillText(value.toFixed(1),3,y(value)+4);
      ctx.strokeStyle=value===100?'#637f88':'#d8e3e7';ctx.lineWidth=1;
      ctx.beginPath();ctx.moveTo(x(0),y(value));ctx.lineTo(x(days),y(value));ctx.stroke();
    }
    for (const day of (compact?[0,180,365]:[0,90,180,270,365])) {
      ctx.fillText(String(day),x(day)-9,height-20);
    }
    ctx.fillText('Days after the historical move',left,height-3);
    series.forEach((item,index)=>{
      ctx.strokeStyle=colors[index];ctx.lineWidth=2.5;ctx.setLineDash(patterns[index]);ctx.beginPath();
      let open=false;
      for (const [day,value] of item.points) {
        if (value===null) {open=false;continue;}
        if (open) ctx.lineTo(x(day),y(value));else ctx.moveTo(x(day),y(value));
        open=true;
      }
      ctx.stroke();
    });
  }
  draw();
  new ResizeObserver(draw).observe(chart);
}
"""


def bars_html(panel):
    if not panel.bars:
        return ''
    limit=max([Decimal(1),*(abs(value) for _,value,_ in panel.bars)]) if panel.signed else Decimal(100)
    rows=[]
    for name,value,display in panel.bars:
        width=float(abs(value)/limit)*(50 if panel.signed else 100)
        start=50-width if value<0 and panel.signed else 50 if panel.signed else 0
        axis=' signed' if panel.signed else ''
        color=' negative' if value<0 else ''
        rows.append(f'<p class="barlabel"><span>{escape(name)}</span><strong>{escape(display)}</strong></p>'
                    f'<div class="track{axis}" aria-hidden="true"><div class="bar{color}" '
                    f'style="left:{start:.4f}%;width:{width:.4f}%"></div></div>')
    labels=(percent(-limit), '0%', percent(limit,signed=True)) if panel.signed else ('0%','100%')
    return ''.join(rows)+'<div class="axis">'+''.join('<span>'+escape(mark)+'</span>' for mark in labels)+'</div>'


def lines_html(series):
    if not series:
        return ''
    strokes=('Solid','Dashed','Dotted')
    content=[{'points':[(day,float(value) if value is not None else None) for day,value in points]}
             for _,points in series]
    values=escape(json.dumps(content,separators=(',',':')),quote=True)
    legend=''.join(f'<span>{style} · {escape(day)}</span>' for style,(day,_) in zip(strokes,series))
    return (f'<p class="legend">{legend}</p><canvas width="900" height="350" data-series="{values}" '
            'aria-label="Price paths indexed to 100. Forward returns are in the table."></canvas>')


def render_html(title,summary,panels,refs):
    sections=[]
    for panel in panels:
        notes=''.join('<p class="note">'+escape(note)+'</p>' for note in panel.notes)
        charts=bars_html(panel)+lines_html(panel.series)
        table=''
        if panel.rows:
            head=''.join(f'<th scope="col">{escape(col)}</th>' for col in panel.headers)
            rows=''.join('<tr>'+''.join(f'<td data-label="{escape(column,quote=True)}">{escape(cell)}</td>'
                        for column,cell in zip(panel.headers,row))+'</tr>' for row in panel.rows)
            table=f'<div class="data"><table><thead><tr>{head}</tr></thead><tbody>{rows}</tbody></table></div>'
        sections.append(f'<section><h2>{escape(panel.title)}</h2>{notes}{charts}{table}</section>')
    citations=''.join(f'<li><a href="{escape(url,quote=True)}">{escape(urlsplit(url).hostname or url)}</a></li>'
                      for url in refs.links)
    if citations:
        sections.append('<section><h2>Sources</h2><ol>'+citations+'</ol></section>')
    return ('<!doctype html><html lang="en"><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width, initial-scale=1">'
            '<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; style-src \'unsafe-inline\'; script-src \'unsafe-inline\'">'
            f'<title>{escape(title)}</title><style>{STYLE}</style></head><body>'
            f'<header><h1>{escape(title)}</h1><p class="caption">{escape(summary)}</p></header>'
            +''.join(sections)+f'<script>{PLOT}</script></body></html>\n')


def render_text(title,summary,panels,refs):
    lines=[title,summary,'']
    for panel in panels:
        lines.extend([panel.title,*panel.notes])
        for row in panel.rows:
            lines.append(' · '.join(f'{column} {cell}' for column,cell in zip(panel.headers,row)))
        lines.append('')
    if refs.links:
        lines.extend(f'[{number}] {url}' for url,number in refs.links.items())
    return '\n'.join(lines).rstrip()+'\n'


def main():
    sys.stdout.reconfigure(encoding='utf-8')
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--view',choices=VIEWS,required=True)
    parser.add_argument('--dimension',choices=('holding','sector','currency'),default='holding')
    parser.add_argument('--format',choices=('preview','text','html'),default='preview')
    args=parser.parse_args()
    try:
        raw=sys.stdin.buffer.read(MAX_REPORT+1)
        if len(raw)>MAX_REPORT:
            raise ValueError('The report exceeds the presentation size limit.')
        panels,summary,refs=present(json.loads(raw),args.view,args.dimension)
        title=VIEWS[args.view]
        if args.format=='html':
            output=render_html(title,summary,panels,refs)
        elif args.format=='text':
            output=render_text(title,summary,panels,refs)
        else:
            output=summary if len(summary)<=1024 else summary[:1023]+'…'
    except (ValueError,TypeError,KeyError,AttributeError,InvalidOperation,RecursionError) as error:
        parser.exit(1,(str(error) if type(error) is ValueError else 'This report could not be presented.')+'\n')
    print(output,end='' if output.endswith('\n') else '\n')


if __name__=='__main__':
    main()
