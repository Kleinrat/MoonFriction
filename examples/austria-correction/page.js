const get = id => document.getElementById(id);
let latest;
function rows(id, values) {
  get(id).replaceChildren(...values.map(cells => {
    const row = document.createElement('tr');
    for (const value of cells) row.insertCell().textContent = value;
    return row;
  }));
}
get('run').onclick = () => {
  get('run').disabled = true;
  get('result').hidden = true;
  get('status').textContent = '正在校验文件并比较全部记录…';
  const worker = new Worker('./worker.js');
  function finish(message) {
    worker.terminate();
    get('status').textContent = message;
    get('run').disabled = false;
  }
  worker.onerror = e => finish('复验失败：' + e.message);
  worker.onmessage = ({data}) => {
    if (data.error) return finish('复验失败：' + data.error);
    latest = data.result;
    const [before, after] = latest.totals;
    get('total').textContent = before.toLocaleString('en-US') + ' → ' + after.toLocaleString('en-US') + ' 条记录，补回 ' + latest.games.length + ' 场。';
    rows('venues', latest.groups.map(g => [g.key.join(' / '),g.old_count,g.new_count,'+' + g.delta]));
    rows('games', latest.games.map(({values:v,lines}) => [v.date,v.home_team,v.home_score + ' – ' + v.away_score,v.away_team,lines[0]]));
    const [chronological, reversed, fixed] = latest.alerts;
    get('directions').textContent = '按发布时间比较，记录增加，减少提醒为 ' + chronological + '。事后把更正版作为完整基准，检查旧版时有 ' + reversed + ' 个地点记录偏少；用同一基准检查更正版，提醒回到 ' + fixed + '。';
    get('comparison').textContent = '以更正版为基准，诊断定位了旧版缺少的 ' + latest.diagnosisAgainstCorrected.missing.length + ' 场比赛，逐场核对了地点和更正版行号。SQLite ' + latest.sqlite + ' 用独立 CSV 解析器读入原始文件，按国家和城市核对全部 ' + latest.venues + ' 个地点，再按九列完整内容计算每种记录的出现次数。两版都有以下重复的「日期、主队、客队」组合；逐行计数确认它们没有变化。';
    get('conflicts').replaceChildren(...latest.conflicts.map(c => {
      const li = document.createElement('li'); li.textContent = c.key.join(' / '); return li;
    }));
    get('result').hidden = false;
    finish('复验通过：文件指纹、分组变化和补回的每一行均已核对。');
  };
  worker.postMessage('run');
};
get('download').onclick = () => {
  const url = URL.createObjectURL(new Blob([JSON.stringify(latest,null,2)],{type:'application/json'}));
  const link = document.createElement('a'); link.href = url; link.download = 'austria-correction.json'; link.click();
  setTimeout(() => URL.revokeObjectURL(url),1000);
};
get('status').textContent = '点击后将在浏览器内运行 MoonFriction 和 SQLite，并核对两份原始文件的 SHA-256。';
get('run').disabled = false;
