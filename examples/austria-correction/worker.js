self.onmessage = async ({data}) => {
  try {
    importScripts('./papaparse.min.js', './sql-wasm.js');
    const [mf, {snapshots, decodeSnapshot, replay}, SQL] =
      await Promise.all([import('./api.js'), import('./replay.mjs'), initSqlJs()]);
    const texts = await Promise.all(snapshots.map((spec, i) => decodeSnapshot(data[i], spec)));
    self.postMessage({result:replay(mf, SQL, Papa, texts)});
  } catch (e) { self.postMessage({error:String(e.message ?? e)}); }
};
