// Join a master and a detail CSV using an explicit two-party contract.
// All event counts and status decisions come from the MoonBit API.
import {open_projected_lookup_csv, audit_event_totals_json} from '../_build/js/release/build/src/api/api.js';
import {columns,name,shape,readRegular} from './trace.mjs';
import {parsePlan} from './strict-plan.mjs';

const utf8=bytes=>new TextDecoder('utf-8',{fatal:true}).decode(bytes);

export async function auditEvents([master,detail,ruleFile,...extra]) {
  if (!master || !detail || !ruleFile || extra.length) throw Error('Usage: csv events MASTER.csv DETAILS.csv RULE.json');
  const rule=parsePlan(utf8(await readRegular(ruleFile,1048576,ruleFile)));
  shape(rule,['keys','references','parties','actor','totals'],'Event rule');
  for (const k of ['keys','references','parties']) columns(rule[k],k);
  name(rule.actor,'actor');
  if (!Array.isArray(rule.totals) || rule.totals.length) columns(rule.totals,'totals');
  if (rule.keys.length!==rule.references.length || rule.parties.length!==2 ||
      ![0,2].includes(rule.totals.length)) throw Error('Expected equal key widths, two parties and zero or two totals');
  async function load(file,fields) {
    const bytes=await readRegular(file,16*1024*1024,file);
    return open_projected_lookup_csv(file,utf8(bytes),[...new Set(fields)]);
  }
  const p=await load(master,[...rule.keys,...rule.parties,...rule.totals]);
  const c=await load(detail,[...rule.references,rule.actor]);
  const report=JSON.parse(audit_event_totals_json(p,c,JSON.stringify(rule)));
  if (!report.complete) throw Error(report.message || 'Failed to read event inputs');
  return {report,exitCode:report.ok?0:1};
}
