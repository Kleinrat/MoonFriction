self.onmessage = async () => {
  try {
    importScripts('./papaparse.min.js', './sql-wasm.js');
    const [mf, {snapshots, decodeSnapshot, replay}, SQL] =
      await Promise.all([import('./api.js'), import('./replay.mjs'), initSqlJs()]);
    const texts = await Promise.all(snapshots.map(async spec => {
      const response = await fetch('./' + spec.name + '.csv.gz');
      if (!response.ok) throw new Error(spec.name + ' 快照加载失败');
      return decodeSnapshot(await response.arrayBuffer(), spec);
    }));
    self.postMessage({result:replay(mf, SQL, Papa, texts)});
  } catch (e) { self.postMessage({error:String(e.message ?? e)}); }
};
