import assert from 'node:assert/strict';
import {createHash} from 'node:crypto';
import {mkdtemp,writeFile,readFile,rm,symlink,mkdir,copyFile} from 'node:fs/promises';
import os from 'node:os';import path from 'node:path';
import {execFile,execFileSync,spawnSync} from 'node:child_process';
import {createServer} from 'node:http';
import {once} from 'node:events';
import {promisify} from 'node:util';
import {loadBundle,exportBundle} from './cli.mjs';
import {inspect_data_package_json,validate_mixed_json} from '../_build/js/release/build/src/api/api.js';
const temp=await mkdtemp(path.join(os.tmpdir(),'moonfriction-test-'));
try{
 const chinese=path.join(temp,'中文项目');
 await mkdir(path.join(chinese,'scripts'),{recursive:true});
 await mkdir(path.join(chinese,'_build/js/release/build/src/api'),{recursive:true});
 await copyFile('scripts/cli.mjs',path.join(chinese,'scripts/cli.mjs'));
 await copyFile('_build/js/release/build/src/api/api.js',path.join(chinese,'_build/js/release/build/src/api/api.js'));
 await writeFile(path.join(chinese,'package.json'),'{"type":"module"}');
 const fromChinese=JSON.parse(execFileSync(process.execPath,[path.join(chinese,'scripts/cli.mjs'),'validate',path.resolve('examples/shop/datapackage.json')],{encoding:'utf8'}));
 assert.equal(fromChinese.ok,true);
 const checkJson = (...mappings) => spawnSync(process.execPath, [
   'scripts/cli.mjs', 'validate-json', 'examples/shop/datapackage.json', ...mappings,
 ], {encoding: 'utf8'});
 const products = 'products=examples/shop/products.json';
 const orders = 'orders=examples/shop/orders.json';
 const validJson = checkJson(orders, products);
 assert.equal(validJson.status, 0, validJson.stderr);
 assert.deepEqual(JSON.parse(validJson.stdout).resources, [{name:'products',rows:1},{name:'orders',rows:1}]);
 const orderFile = path.join(temp, '订单.json');
 await writeFile(orderFile, '[{"id":101,"product_id":9007199254740992,"quantity":1}]');
 const invalidJson = checkJson(products, 'orders=' + orderFile);
 assert.equal(invalidJson.status, 1);
 const linkError = JSON.parse(invalidJson.stdout).errors[0];
 assert.equal(linkError.code, 'foreign-key');
 assert.equal(linkError.resource, 'orders');
 assert.equal(linkError.row, 1);
 const explainJson = (...mappings) => spawnSync(process.execPath, [
   'scripts/explain.mjs', '--json', 'examples/shop/datapackage.json', ...mappings,
 ], {encoding:'utf8'});
 const human = explainJson(products, 'orders=' + orderFile);
 assert.equal(human.status, 1);
 for (const hint of ['orders', '数据记录 1', 'product_id', '引用的记录不存在', '建议：']) {
   assert.ok(human.stdout.includes(hint), human.stdout);
 }
 assert.equal(explainJson(products, orders).status, 0);
 assert.equal(explainJson().status, 2);
 await writeFile(orderFile, '[');
 const syntax = checkJson(products, 'orders=' + orderFile);
 assert.equal(syntax.status, 1);
 assert.equal(JSON.parse(syntax.stdout).errors[0].resource, 'orders');
 assert.equal(checkJson(products).status, 1);
 assert.equal(checkJson(products, orders, orders).status, 1);
 assert.equal(checkJson('orders').status, 2);
 assert.equal(checkJson('orders=' + path.join(temp, 'missing.json')).status, 2);
 const original=await loadBundle('examples/shop/datapackage.json');assert.equal(original.report.ok,true);
 // Callers must be able to classify a decode failure without parsing its message.
 const brokenManifest = path.join(temp, 'broken.json');
 for (const encoding of ['utf-16be', 'utf-16le']) {
   await writeFile(brokenManifest, JSON.stringify({resources:[{
     name:'broken', path:'short.csv', encoding, schema:{fields:[{name:'id',type:'string'}]}
   }]}));
   await writeFile(path.join(temp,'short.csv'), Buffer.of(0xff));
   await assert.rejects(loadBundle(brokenManifest), {
     code:'ERR_ENCODING_INVALID_ENCODED_DATA', message:/short\.csv/
   });
 }
 // Both resources share external schema and dialect documents across all CLI readers.
 const shared = path.join(temp, 'shared');
 await mkdir(shared);
 const schemaFile = path.join(shared, 'columns.json');
 const descriptorFile = path.join(shared, 'datapackage.json');
 const sharedResources = ['first', 'second'].map(name => ({
   name, path: name + '.csv', schema: 'columns.json', dialect: 'csv-format.json',
 }));
 const descriptor = {resources:sharedResources};
 const dialectFile = path.join(shared, 'csv-format.json');
 const dialectText = '{"delimiter":";"}';
 await writeFile(dialectFile, dialectText);
 await writeFile(schemaFile, '{"fields":[{"name":"id","type":"integer"}],"primaryKey":"id"}');
 for (const item of sharedResources) await writeFile(path.join(shared, item.path), 'id\n1\n');
 await writeFile(descriptorFile, JSON.stringify(descriptor));
 const sharedBundle = await loadBundle(descriptorFile);
 assert.ok(sharedBundle.report.ok);
 const sharedJson = path.join(shared,'rows.json');
 await writeFile(sharedJson,'[{"id":1}]');
 const runShared = (...args) => spawnSync(process.execPath,
   ['scripts/cli.mjs',args[0],descriptorFile,...args.slice(1)], {encoding:'utf8'});
 assert.equal(runShared('inspect').status,0);
 assert.equal(runShared('validate-json','first='+sharedJson,'second='+sharedJson).status,0);
 for (const invalidDialect of ['{', '[]', '12']) {
   await writeFile(dialectFile,invalidDialect);
   for (const args of [['inspect'], ['validate-json','first='+sharedJson,'second='+sharedJson]]) {
     const result = runShared(...args);
     assert.equal(result.status,1,result.stderr);
     const [issue] = JSON.parse(result.stdout).errors;
     assert.deepEqual([issue.code,issue.resource,issue.field],['descriptor','first','dialect']);
     assert.match(issue.message,/csv-format\.json/);
   }
 }
 await writeFile(dialectFile,dialectText);
 const humanShared = spawnSync(process.execPath, ['scripts/explain.mjs','--json',descriptorFile,
   'first='+sharedJson, 'second='+sharedJson], {encoding:'utf8'});
 assert.equal(humanShared.status,0,humanShared.stdout+humanShared.stderr);
 const moved = path.join(temp, 'portable');
 await exportBundle(sharedBundle,moved);
 await rm(schemaFile);
 assert.ok((await loadBundle(path.join(moved,'datapackage.json'))).report.ok);
 await assert.rejects(loadBundle(descriptorFile), /ENOENT/);
 await writeFile(schemaFile,'{');
 assert.equal((await loadBundle(descriptorFile)).report.errors[0].resource, 'first');
 await rm(schemaFile);
 await symlink(path.resolve('examples/shop/datapackage.json'),schemaFile);
 await assert.rejects(loadBundle(descriptorFile),/escapes/);
 for (const ref of ['../outside.json','https://example.org/schema.json','/tmp/schema.json']) {
   sharedResources[0].schema=ref;
   await writeFile(descriptorFile,JSON.stringify(descriptor));
   assert.equal((await loadBundle(descriptorFile)).report.errors[0].field,'schema');
 }
 const dest=path.join(temp,'exported');await exportBundle(original,dest);
 const copied=await loadBundle(path.join(dest,'datapackage.json'));assert.equal(copied.report.ok,true);assert.deepEqual(copied.descriptor,original.descriptor);
 assert.equal(await readFile(path.join(dest,'products.csv'),'utf8'),await readFile('examples/shop/products.csv','utf8'));
 await assert.rejects(exportBundle(original,dest),/already exists/);
 await writeFile(path.join(dest,'orders.csv'),'id,product_id,quantity\n101,999,1\n');
 const bad=await loadBundle(path.join(dest,'datapackage.json'));assert.equal(bad.report.ok,false);assert(bad.report.errors.some(e=>e.code==='foreign-key'));
 await assert.rejects(exportBundle(bad,path.join(temp,'bad')),/invalid package/);
 await rm(path.join(dest,'products.csv'));await symlink(path.resolve('examples/shop/products.csv'),path.join(dest,'products.csv'));
 await assert.rejects(loadBundle(path.join(dest,'datapackage.json')),/escapes/);
 const general = path.join(temp, 'general');
 await mkdir(general);
 const generalManifest = path.join(general, 'package.json');
 const generalDestination = path.join(temp, 'general-export');
 const bytes = Buffer.from([0, 255, 17, 0]);
 await writeFile(path.join(general, 'part-a.bin'), bytes.subarray(0, 2));
 await writeFile(path.join(general, 'part-b.bin'), bytes.subarray(2));
 await writeFile(path.join(general, 'schema.json'), '{"description":"arbitrary resource schema"}');
 const hash = 'sha256:' + createHash('sha256').update(bytes).digest('hex');
 const resource = {
   name: 'binary', path: ['part-a.bin', 'part-b.bin'], format: 'binary',
   schema: 'schema.json', bytes: bytes.length, hash,
 };
 const generalDescriptor = {resources: [resource, {name:'inline', data:{items:[1]}},
   {name:'remote', path:'https://example.org/part'}]};
 const generic = (...args) => spawnSync(process.execPath, ['scripts/cli.mjs', ...args], {encoding:'utf8'});
 // Reading a local datetime or standalone geometry does not authorize export.
 const compatFile = 'examples/frictionless-import/datapackage.json';
 const compat = await loadBundle(compatFile);
 assert.equal(compat.report.ok, true);
 assert.equal(compat.report.warning_count, 2);
 assert.deepEqual(compat.report.warnings.map(issue => issue.code).sort(),
   ['datetime-no-zone', 'topojson-fragment']);
 assert.deepEqual(await loadBundle(compatFile, {compatFrictionless:true}), compat);
 const blocked = path.join(temp, 'blocked');
 await assert.rejects(exportBundle(compat, blocked), /validation-only/);
 for (const options of [{strict:true}, {compatFrictionless:false}, {exporting:true}, {analyze:true}]) {
   const {report} = await loadBundle(compatFile, options);
   assert.equal(report.ok, false);
   assert.deepEqual(report.errors.map(issue => issue.code), ['type','type']);
   assert.equal('warnings' in report, false);
 }
 await assert.rejects(loadBundle(compatFile, {strict:true, compatFrictionless:true}), /Conflicting/);
 await assert.rejects(loadBundle(compatFile, {exporting:true, compatFrictionless:true}), /validation only/);
 await assert.rejects(loadBundle(compatFile, {analyze:true, compatFrictionless:true}), /validation only/);
 assert.equal(generic('export', compatFile, blocked).status, 1);
 const policyFlags = ['--strict', '--compat-frictionless', '--reference-frictionless'];
 for (const flag of policyFlags) {
   for (const [command, ...args] of [['inspect'], ['inspect-package'], ['export', blocked],
       ['export-package', blocked], ['plan', '--analyze']]) {
     assert.equal(generic(command, compatFile, ...args, flag).status, 2);
   }
   for (const command of ['validate', 'validate-external']) {
     for (const second of policyFlags) assert.equal(generic(command, compatFile, flag, second).status, 2);
   }
 }
 await assert.rejects(readFile(path.join(blocked, 'datapackage.json')), {code:'ENOENT'});

 // An enum in a referenced schema can require compatibility even with no data.
 const localFile = path.join(general, 'local.json');
 const stamp = '2014-01-01T06:00:00';
 const clock = {name:'t',type:'datetime'};
 const events = {name:'events',path:'events.csv',schema:'clock.json'};
 const profileSchemas = path.join(general, 'profiles.json');
 await writeFile(profileSchemas, JSON.stringify({inventory:{type:'object',required:['title']}}));
 await writeFile(localFile, JSON.stringify({profile:'inventory', title:'Events', resources:[events]}));
 await writeFile(path.join(general,events.schema), JSON.stringify({fields:[{...clock,constraints:{enum:[stamp]}}]}));
 await writeFile(path.join(general,events.path), 't\n');
 const empty = await loadBundle(localFile, {profileSchemas});
 assert.equal(empty.report.ok, true);
 assert.equal(empty.validationOnly, true);
 await assert.rejects(exportBundle(empty, blocked), /validation-only/);
 assert.equal((await loadBundle(localFile, {strict:true, profileSchemas})).report.ok, false);
 await writeFile(localFile, JSON.stringify({profile:'inventory', resources:[events]}));
 assert.equal((await loadBundle(localFile, {profileSchemas})).report.errors[0].field, 'profile');

 // Locations must name the granted file, including both sides of a duplicate.
 const granted = '.incoming/events.csv';
 await mkdir(path.join(general,'.incoming'));
 await writeFile(path.join(general,granted), 't\n' + stamp + '\n' + stamp + '\n');
 await writeFile(localFile, JSON.stringify({resources:[{
   name:'events', path:granted, schema:{fields:[clock],primaryKey:'t'},
 }]}));
 const hidden = generic('validate', localFile, '--bind-hidden', granted);
 assert.equal(hidden.status, 1, hidden.stderr);
 const hiddenReport = JSON.parse(hidden.stdout);
 const source = line => ({path:granted,startLine:line,endLine:line});
 assert.deepEqual(hiddenReport.warnings.map(issue => issue.source), [source(2),source(3)]);
 assert.deepEqual(hiddenReport.errors[0].source, source(3));
 assert.deepEqual(hiddenReport.errors[0].firstOccurrence, source(2));

 // The warning cap is independent of the error cap. Logical rows span parts,
 // while the physical lines start again at the header of the second file.
 await writeFile(localFile, JSON.stringify({resources:[{
   name:'events', path:['first.csv','second.csv'], schema:{fields:[clock]},
 }]}));
 await writeFile(path.join(general,'first.csv'), 't\n' + stamp + 'Z\n' + stamp + '+01:00\n');
 await writeFile(path.join(general,'second.csv'), 't\n' + (stamp + '\n').repeat(101) + 'bad\n');
 for (const command of ['validate', 'validate-external']) {
   const disk = command === 'validate-external';
   const result = generic(command, localFile, ...(disk ? ['--max-errors','0'] : []));
   assert.equal(result.status, 1, result.stderr);
   const report = JSON.parse(result.stdout);
   assert.equal(report.warning_count, 101);
   assert.equal(report.warnings.length, 100);
   assert.equal(report.errors.length, disk ? 0 : 1);
   if (disk) assert.equal(report.error_count, 1);
   for (const [index, issue] of report.warnings.entries()) {
     assert.equal(issue.code, 'datetime-no-zone');
     assert.equal(issue.row, index + 3);
     assert.deepEqual(issue.source, {path:'second.csv',startLine:index + 2,endLine:index + 2});
   }
 }
 await writeFile(generalManifest, JSON.stringify(generalDescriptor));
 const exported = generic('export-package', generalManifest, generalDestination);
 assert.equal(exported.status, 0, exported.stderr);
 assert.deepEqual(JSON.parse(await readFile(path.join(generalDestination,'datapackage.json'),'utf8')), generalDescriptor);
 assert.deepEqual(await readFile(path.join(generalDestination,'part-b.bin')), bytes.subarray(2));
 assert.ok(await readFile(path.join(generalDestination,'schema.json')));
 assert.equal(generic('export-package', generalManifest, generalDestination).status, 2);
 await writeFile(path.join(general,'part-b.bin'), Buffer.from([12, 0]));
 const tampered = generic('export-package', generalManifest, path.join(temp,'bad-checksum'));
 assert.equal(tampered.status, 2);
 assert.match(tampered.stderr, /checksum/);
 await writeFile(path.join(general,'part-b.bin'), Buffer.alloc(1));
 const differentSize = generic('export-package', generalManifest, path.join(temp,'bad-size'));
 assert.equal(differentSize.status, 2);
 assert.match(differentSize.stderr, /size/);
 await rm(path.join(general,'part-b.bin'));
 await symlink(path.resolve('examples/shop/products.csv'), path.join(general,'part-b.bin'));
 const escaped = generic('export-package', generalManifest, path.join(temp,'escaped'));
 assert.equal(escaped.status, 2);
 assert.match(escaped.stderr, /escapes/);
 // A referenced Table Schema must satisfy the same rules as the inline form.
 const tableFile = path.join(general, '表结构.json');
 const tableManifest = path.join(general, 'table.json');
 const table = {name:'items', profile:'tabular-data-resource', path:'items.csv', schema:'./表结构.json'};
 const tableDescriptor = {profile:'tabular-data-package', resources:[table]};
 const invalidSchema = {fields:[{type:'integer'}]};
 await writeFile(path.join(general, 'items.csv'), 'id\n1\n');
 await writeFile(tableManifest, JSON.stringify(tableDescriptor));
 assert.equal(generic('inspect-package', tableManifest).status, 0);
 await writeFile(tableFile, JSON.stringify(invalidSchema));
 const tableCopy = path.join(temp, 'table-copy');
 const rejected = generic('export-package', tableManifest, tableCopy);
 assert.equal(rejected.status, 1, rejected.stdout + rejected.stderr);
 await assert.rejects(readFile(path.join(tableCopy, 'datapackage.json')), {code:'ENOENT'});
 await writeFile(tableManifest, JSON.stringify({resources:[{...table, schema:invalidSchema}]}));
 const inline = generic('export-package', tableManifest, tableCopy);
 assert.equal(inline.status, 1);
 assert.deepEqual(JSON.parse(rejected.stdout).errors, JSON.parse(inline.stdout).errors);
 await writeFile(tableManifest, JSON.stringify(tableDescriptor));
 const validSchema = '{"fields":[{"name":"id","type":"integer"}]}';
 await writeFile(tableFile, validSchema);
 assert.equal(generic('export-package', tableManifest, tableCopy).status, 0);
 assert.deepEqual(JSON.parse(await readFile(path.join(tableCopy,'datapackage.json'),'utf8')), tableDescriptor);
 assert.equal(await readFile(path.join(tableCopy,'表结构.json'),'utf8'), validSchema);
 assert.equal(generic('validate', path.join(tableCopy,'datapackage.json')).status, 0);
 const aliasManifest = path.join(general, 'alias.json');
 await writeFile(aliasManifest, JSON.stringify({resources: [{name: 'alias', path: '././datapackage.json', format: 'csv', schema: {fields: [{name: 'id'}]}}]}));
 for (const cmd of ['export', 'export-package']) {
   const result = generic(cmd, aliasManifest, path.join(temp, 'reserved-' + cmd));
   assert.equal(result.status, 2, result.stdout + result.stderr);
   assert.match(result.stderr, /cannot overwrite/);
 }
 // The input descriptor need not be named datapackage.json. Only the exporter
 // reserves this output name. A relative dataset with that name is readable.
 const dataName = path.join(general, 'datapackage.json');
 await writeFile(dataName, 'id\n001\n');
 for (const args of [['validate'], ['validate-external'], ['plan', '--analyze']]) {
   const result = generic(args[0], aliasManifest, ...args.slice(1));
   assert.equal(result.status, 0, result.stdout + result.stderr);
 }
 const imported = await loadBundle(aliasManifest);
 assert.deepEqual(imported.report.resources, [{name:'alias', rows:1}]);
 await assert.rejects(exportBundle(imported, path.join(temp, 'reserved-direct')), /cannot overwrite/);
 assert.equal(await readFile(dataName,'utf8'), 'id\n001\n');
 const fixture = 'examples/standard-exchange/multipart.json';
 const multipart = generic('validate', fixture);
 assert.equal(multipart.status, 0, multipart.stdout + multipart.stderr);
 assert.deepEqual(JSON.parse(multipart.stdout).resources, [{name:'products',rows:3},{name:'shipments',rows:2}]);
 const multipartCopy = path.join(temp, 'multipart-copy');
 assert.equal(generic('export', fixture, multipartCopy).status, 0);
 const multipartManifest = path.join(multipartCopy, 'datapackage.json');
 const exactDescriptor = await readFile(multipartManifest,'utf8');
 assert.match(exactDescriptor, /9007199254740993/);
 assert.equal(generic('validate', multipartManifest).status, 0);
 const badInline = exactDescriptor.replace('"P30"', '"P99"');
 await writeFile(multipartManifest, badInline);
 const badFk = generic('validate', multipartManifest);
 assert.equal(badFk.status, 1, badFk.stdout + badFk.stderr);
 assert.equal(JSON.parse(badFk.stdout).errors[0].code, 'foreign-key');
 await writeFile(multipartManifest, exactDescriptor);
 const annex = path.join(multipartCopy,'products-annex.csv');
 await writeFile(annex,'sku,name\nP10,Duplicate\n');
 const duplicate = generic('validate', multipartManifest);
 assert.equal(duplicate.status, 1);
 assert.ok(JSON.parse(duplicate.stdout).errors.some(error =>
   error.resource === 'products' && error.row === 3 && error.code === 'primary-key-duplicate'));
 await writeFile(annex,'wrong,name\nP30,Pencil\n');
 const badHeader = generic('validate', multipartManifest);
 assert.equal(badHeader.status, 1);
 assert.equal(JSON.parse(badHeader.stdout).errors[0].code, 'header');

 // Framework descriptors split the v1 path array between path and extrapaths.
 const frameworkFile = path.join(general, 'framework.json');
 const frameworkPaths = ['items-a.csv', './分片//第二片.csv'];
 const frameworkText = JSON.stringify({resources:[{
   name:'items', scheme:'multipart', path:frameworkPaths[0], extrapaths:frameworkPaths.slice(1),
   schema:{fields:[{name:'id',type:'integer'}]},
 }]});
 await writeFile(frameworkFile, frameworkText);
 await mkdir(path.join(general,'分片'));
 const firstPart = 'id\n1\n';
 const badPart = 'id\nbad\n';
 await writeFile(path.join(general,frameworkPaths[0]), firstPart);
 await writeFile(path.join(general,frameworkPaths[1]), badPart);
 assert.deepEqual(JSON.parse(inspect_data_package_json(frameworkText)).resources[0].paths, frameworkPaths);
 const batch = parts => JSON.parse(validate_mixed_json(frameworkText, JSON.stringify([{name:'items',parts}])));
 assert.equal(batch([firstPart]).errors[0].code, 'input');
 // The same completeness rule applies to v1 path arrays and inline data.
 for (const [locator, count] of [
   [{path:frameworkPaths}, 2],
   [{path:frameworkPaths[0]}, 1],
   [{data:[{id:1}]}, 0],
   [{path:frameworkPaths[0],scheme:'multipart',extrapaths:frameworkPaths.slice(1)}, 2],
 ]) {
   const descriptor = JSON.stringify({resources:[{name:'items',...locator,schema:{fields:[{name:'id',type:'integer'}]}}]});
   for (let n = 0; n <= 3; n++) {
     const supplied = JSON.stringify([{name:'items',parts:Array(n).fill(firstPart)}]);
     const report = JSON.parse(validate_mixed_json(descriptor, supplied));
     assert.equal(report.ok, n === count, JSON.stringify({locator,n,report}));
     if (n !== count) assert.equal(report.errors[0].code, 'input');
   }
 }
 assert.equal(batch([firstPart,badPart]).errors[0].source.path, frameworkPaths[1]);
 assert.equal(batch([firstPart,'id\n2\n']).resources[0].rows, 2);
 for (const cmd of ['validate', 'validate-external', 'export']) {
   const result = generic(cmd, frameworkFile, ...(cmd === 'export' ? [path.join(temp,'bad-frame')] : []));
   assert.equal(result.status, 1, result.stdout + result.stderr);
   const [problem] = JSON.parse(result.stdout).errors;
   assert.deepEqual([problem.code,problem.row,problem.source.path], ['type',2,frameworkPaths[1]]);
 }
 // A missing header is a file-level finding. Anchor it at the start of the
 // part, even if a CRLF after a comment advanced the streaming cursor.
 const comments = JSON.parse(frameworkText);
 comments.resources[0].dialect = {header:true,commentChar:'#'};
 const commentsFile = path.join(general,'comments.json');
 await writeFile(commentsFile, JSON.stringify(comments));
 for (const [text, line, missing] of [
   ['',1,true], ['# only\r\n# nothing\r\n',1,true], ['# 备注\n# 没有表头',1,true],
   ['# 备注\r\nother\r\n',2,false], ['# 备注\n\n',2,false],
 ]) {
   await writeFile(path.join(general,frameworkPaths[1]), text);
   for (const mode of ['validate','validate-external']) {
     const result = generic(mode, commentsFile);
     assert.equal(result.status, 1, result.stdout + result.stderr);
     const [error] = JSON.parse(result.stdout).errors;
     assert.deepEqual([error.code,error.row,error.source], ['header',0,
       {path:frameworkPaths[1],startLine:line,endLine:line}]);
     assert.equal(error.message.includes('No CSV header found'), missing, error.message);
   }
 }
 await writeFile(path.join(general,frameworkPaths[1]), badPart);
 const requests = [];
 const server = createServer((request,response) => {
   requests.push(request.url);
   switch (request.url) {
     case '/datapackage.json':
       response.end(JSON.stringify({resources:[{name:'items',path:['first.csv','second.csv'],
         schema:'schema.json',dialect:'dialect.json',encoding:'iso-8859-1'}]}));
       break;
     case '/profile.json':
       response.end(JSON.stringify({type: 'object', required: ['title']}));
       break;
     case '/schema.json':
       response.end(JSON.stringify({fields:[{name:'id',type:'integer'},{name:'title'}],primaryKey:'id'}));
       break;
     case '/dialect.json':
       response.end(JSON.stringify({header:false, delimiter:';', lineTerminator:'\n'}));
       break;
     case '/first.csv':
       response.end(Buffer.from('1;café\n','latin1'));
       break;
     case '/second.csv':
       response.end(Buffer.from('2;olé\n','latin1'));
       break;
     case '/redirect.csv':
       response.writeHead(302, {location:'/first.csv'}).end();
       break;
     default:
       response.writeHead(404).end();
   }
 });
 try {
   server.listen(0, '127.0.0.1');
   await once(server,'listening');
   const url = 'http://127.0.0.1:' + server.address().port;
   const remoteDescriptor = {
     resources:[{name:'items',path:[url+'/first.csv',url+'/second.csv'],schema:url+'/schema.json',
       dialect:url+'/dialect.json',encoding:'iso-8859-1'}],
   };
   const remoteManifest = path.join(temp,'remote.json');
   await writeFile(remoteManifest,JSON.stringify(remoteDescriptor));
   assert.equal(generic('validate', remoteManifest).status, 1);
   assert.deepEqual(requests, []);
   const runAsync = promisify(execFile);
   const remote = await runAsync(process.execPath,['scripts/cli.mjs','validate',remoteManifest,'--allow-remote']);
   assert.deepEqual(JSON.parse(remote.stdout).resources,[{name:'items',rows:2}]);
   assert.deepEqual(requests, ['/schema.json','/dialect.json','/first.csv','/second.csv']);
   remoteDescriptor.resources[0].path = url+'/redirect.csv';
   await writeFile(remoteManifest,JSON.stringify(remoteDescriptor));
   await assert.rejects(runAsync(process.execPath,['scripts/cli.mjs','validate',remoteManifest,'--allow-remote']),
     error => error.code === 2 && JSON.parse(error.stderr).ok === false);
   assert.equal(requests.at(-1), '/redirect.csv');
   const remotePackage = url + '/datapackage.json';
   const fromRemote = await runAsync(process.execPath, ['scripts/cli.mjs','validate',remotePackage,'--allow-remote']);
   assert.deepEqual(JSON.parse(fromRemote.stdout).resources, [{name:'items',rows:2}]);
   const remoteCopy = path.join(temp,'remote-export');
   await runAsync(process.execPath, ['scripts/cli.mjs','export',remotePackage,remoteCopy,'--allow-remote']);
   assert.equal(generic('validate', path.join(remoteCopy,'datapackage.json')).status, 0);
   assert.deepEqual(await readFile(path.join(remoteCopy,'first.csv')),Buffer.from('1;café\n','latin1'));

   const profileManifest = path.join(temp, 'remote-profile.json');
   const profiled = {profile: url + '/profile.json', title: 'Catalog',
     resources: [{name: 'items', data: []}]};
   await writeFile(profileManifest, JSON.stringify(profiled));
   const requestsBeforeProfile = requests.length;
   const disabled = generic('inspect-package', profileManifest);
   assert.equal(disabled.status, 1);
   assert.equal(JSON.parse(disabled.stdout).errors[0].code, 'unsupported');
   assert.equal(requests.length, requestsBeforeProfile);
   await runAsync(process.execPath, ['scripts/cli.mjs', 'inspect-package', profileManifest, '--allow-remote']);
   assert.deepEqual(requests.slice(requestsBeforeProfile), ['/profile.json']);
   delete profiled.title;
   await writeFile(profileManifest, JSON.stringify(profiled));
   await assert.rejects(
     runAsync(process.execPath, ['scripts/cli.mjs', 'inspect-package', profileManifest, '--allow-remote']),
     error => error.code === 1 && JSON.parse(error.stdout).errors[0].field === 'profile'
   );
 } finally {
   await new Promise(resolve => server.close(resolve));
 }
 console.log('Host integration: import, export, metadata/byte preservation, overwrite refusal, foreign key failure and symlink containment and Chinese CLI path passed');
}finally{await rm(temp,{recursive:true,force:true});}
