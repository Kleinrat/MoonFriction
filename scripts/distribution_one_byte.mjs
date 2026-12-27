// Used only by the external validator subprocess. Check the actual yielded chunks.
import fs from 'node:fs';
import {syncBuiltinESMExports} from 'node:module';

const open = fs.createReadStream;
let bytes = 0;
fs.createReadStream = (file, options = {}) => {
  if (!String(file).endsWith('.csv')) return open(file, options);
  const stream = open(file, {...options, highWaterMark: 1});
  const iterate = stream[Symbol.asyncIterator].bind(stream);
  stream[Symbol.asyncIterator] = async function* () {
    for await (const chunk of iterate()) {
      if (chunk.length !== 1) throw new Error('Expected a one-byte CSV read');
      bytes++;
      yield chunk;
    }
  };
  return stream;
};
syncBuiltinESMExports();
process.on('exit', () => {
  fs.writeFileSync(process.env.MF_SHORT_READ_COUNT, String(bytes));
});
