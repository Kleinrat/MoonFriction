// Exercise the public MoonBit export directly. The Python reader supplies the
// original descriptor and each UTF-8 part, including its physical newlines.
import {readFileSync} from 'node:fs';
import {validate_mixed_json} from '../_build/js/release/build/src/api/api.js';

const {descriptor, inputs} = JSON.parse(readFileSync(0, 'utf8'));
process.stdout.write(validate_mixed_json(descriptor, JSON.stringify(inputs)));
