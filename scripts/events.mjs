// Join a master and a detail CSV using an explicit two-party contract.
// All event counts and status decisions come from the MoonBit API.
import {open_projected_lookup_csv, audit_event_totals_json, compare_event_audits_json} from '../_build/js/release/build/src/api/api.js';
import {columns,name,shape,readRegular} from './trace.mjs';
import {parsePlan} from './strict-plan.mjs';

const utf8=bytes=>new TextDecoder('utf-8',{fatal:true}).decode(bytes);

export async function auditEvents([master,detail,ruleFile,...extra]) {
  const coverage = extra.length === 4 && extra[3] === '--require-coverage';
  if (!master || !detail || !ruleFile || (extra.length &&
      (extra[0] !== '--previous' || (extra.length !== 3 && !coverage) || !extra[1] || !extra[2]))) {
    throw Error('Usage: csv events MASTER.csv DETAILS.csv RULE.json [--previous OLD_MASTER.csv OLD_DETAILS.csv [--require-coverage]]');
  }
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
  const parentFields=[...rule.keys,...rule.parties,...rule.totals];
  const detailFields=[...rule.references,rule.actor];
  const p=await load(master,parentFields);
  const c=await load(detail,detailFields);
  const report=JSON.parse(extra.length ?
    compare_event_audits_json(await load(extra[1],parentFields),await load(extra[2],detailFields),
      p,c,JSON.stringify(rule),coverage) :
    audit_event_totals_json(p,c,JSON.stringify(rule)));
  if (!report.complete) throw Error(report.message || 'Failed to read event inputs');
  return {report,exitCode:report.ok?0:1};
}
