(async () => {
    const f = __FIXTURES__;
    const pause = ms => new Promise(resolve => setTimeout(resolve, ms));
    const downloads=[];
    window.gtFbaCustomerDownloadMetadata=[];
    const nativeSend=XMLHttpRequest.prototype.send;
    XMLHttpRequest.prototype.send=function(body){
        if(typeof body==='string' && (body.includes('action_generate_claim_pdf')||body.includes('action_export_claim_package'))){
            this.addEventListener('load',()=>{
                const result=JSON.parse(this.responseText).result;
                if(result?.url)downloads.push(result.url);
            });
        }
        return nativeSend.call(this,body);
    };
    const visible = e => e && e.getClientRects().length && !e.disabled;
    const all = (selector, root=document) => [...root.querySelectorAll(selector)].filter(visible);
    const scope = () => all('.modal').at(-1) || document;
    const wait = async (fn, label='UI response') => {
        for (let i=0; i<240; i++) {
            const error = document.querySelector('.o_error_dialog');
            if (error) throw new Error(label+': '+error.innerText);
            const found = fn(); if (found) return found;
            await pause(150);
        }
        throw new Error('Timed out '+label+': '+document.body.innerText.slice(-4000));
    };
    const widget = (name, root=scope()) => all('.o_field_widget[name="'+name+'"]',root).at(-1);
    const enter = async (element,value) => {
        element.focus();
        const setter=Object.getOwnPropertyDescriptor(element.tagName==='TEXTAREA'?HTMLTextAreaElement.prototype:HTMLInputElement.prototype,'value').set;
        setter.call(element,String(value));
        element.dispatchEvent(new Event('input',{bubbles:true}));
        element.dispatchEvent(new Event('change',{bubbles:true}));
        element.blur(); await pause(200);
    };
    const input = async (name,value,root=scope()) => {
        const w=await wait(()=>widget(name,root),'field '+name);
        let el=all('input:not([type="file"]),textarea',w)[0];
        if (!el) { all('button',w)[0]?.click(); el=await wait(()=>all('input,textarea',w)[0],'editable '+name); }
        await enter(el,value);
    };
    const select = async (name,value,root=scope()) => {
        const w=await wait(()=>widget(name,root),'selection '+name);
        const labels={closed:'Closed',ready:'Mark Ready for Claim Preparation',dispatch:'Actual dispatch date',ownership:'Ownership Proof',review:'Under Review',additional:'Additional Supporting Document'};
        (await wait(()=>all('.o_select_menu_toggler',w)[0],'selection control '+name)).click();
        const label=labels[value]||value;
        (await wait(()=>all('[data-choice-index]').find(e=>e.textContent.trim()===label),'selection choice '+label)).click();
        await pause(250);
    };
    const check = async (name,wanted=true,root=scope()) => {
        const el=await wait(()=>widget(name,root)?.querySelector('input[type="checkbox"]'),'checkbox '+name);
        if(el.checked!==wanted)el.click();await pause(150);
    };
    const relation = async (name,value,root=scope()) => {
        const w=await wait(()=>widget(name,root),'relation '+name);
        const el=await wait(()=>all('input',w)[0],'relation input '+name);
        el.focus(); await enter(el,value);el.focus();
        el.dispatchEvent(new Event('input',{bubbles:true}));
        const option=await wait(()=>all('.o-autocomplete--dropdown-item').find(e=>e.textContent.includes(value) && !e.textContent.trim().startsWith('Create')),'choice '+name+' = '+value);
        option.click(); await pause(350);
    };
    const click = async (name,root=null) => {
        const before=downloads.length;
        (await wait(()=>all('button[name="'+name+'"]',root||scope())[0],'button '+name)).click();
        if(['action_generate_claim_pdf','action_export_claim_package'].includes(name)){
            await wait(()=>downloads.length>before,'completed export '+name);
            const response=await fetch(downloads[before],{credentials:'same-origin'});
            if(!response.ok)throw new Error('Customer export download denied');
            const bytes=new Uint8Array(await response.arrayBuffer());
            if(name==='action_generate_claim_pdf' && new TextDecoder().decode(bytes.slice(0,5))!=='%PDF-')throw new Error('Customer PDF signature invalid');
            if(name==='action_export_claim_package' && (bytes[0]!==80||bytes[1]!==75))throw new Error('Customer ZIP signature invalid');
            const digest=await crypto.subtle.digest('SHA-256',bytes);
            const sha256=[...new Uint8Array(digest)].map(b=>b.toString(16).padStart(2,'0')).join('');
            window.gtFbaCustomerDownloadMetadata.push({action:name,url:downloads[before],bytes:bytes.length,sha256});
            console.log('CUSTOMER DOWNLOAD: '+name+' '+bytes.length+' actual bytes');
        }
        await pause(450);
        const error=document.querySelector('.o_error_dialog');
        if(error)throw new Error('Action '+name+': '+error.innerText);
    };
    const tab = async name => {
        (await wait(()=>all('.o_notebook .nav-link',scope()).find(e=>e.textContent.trim()===name),'tab '+name)).click();await pause(200);
    };
    const save = async () => {
        const root=scope();
        const button=all('.o_form_button_save',root)[0] || all('button',root).find(e=>['Save','Save & Close'].includes(e.textContent.trim()));
        if(button){button.click();await pause(550);}
        const invalid=all('.o_field_invalid',scope());
        if(invalid.length)throw new Error('Invalid fields: '+invalid.map(e=>e.getAttribute('name')).join(','));
    };
    const step = text => console.log('CUSTOMER STEP: '+text);
    await wait(()=>window.odoo?.__WOWL_DEBUG__?.root?.env?.services?.action,'Odoo client');
    const action=odoo.__WOWL_DEBUG__.root.env.services.action;
    const open = async (model,id=false) => {
        await action.doAction({type:'ir.actions.act_window',res_model:model,res_id:id||false,views:[[false,'form']]});
        await wait(()=>document.querySelector('.o_form_view'),'form '+model);await pause(300);
    };
    const menu = async xmlid => {
        const menuIds={action_shortage_analysis:'menu_shortage_analysis',action_claim_analysis:'menu_claim_analysis',
            action_deadlines:'menu_deadline_analysis',action_recovery_analysis:'menu_recovery_analysis',action_dashboard:'menu_dashboard'};
        if(xmlid!=='action_dashboard'){
            (await wait(()=>all('[data-menu-xmlid="gt_amazon_fba_inbound_shortages.menu_reporting"]')[0],'Reporting menu')).click();
        }
        (await wait(()=>all('[data-menu-xmlid="gt_amazon_fba_inbound_shortages.'+menuIds[xmlid]+'"]')[0],'native menu '+xmlid)).click();
        await pause(400);
        await wait(()=>document.querySelector('.o_list_view,.o_pivot table,.o_graph_renderer canvas,.gt_fba_dashboard'),'menu '+xmlid);
    };
    const recordId = async model => {
        await wait(()=>action.currentController?.props?.resModel===model,'record model '+model);
        const controller=action.currentController;
        const id=await wait(()=>controller?.props?.resId || controller?.getLocalState?.()?.resId || Number(location.pathname.match(/\/(\d+)$/)?.[1]),'saved record id');
        if(!id)throw new Error('Saved record id missing: '+location.pathname);
        return id;
    };
    const addRow = async name => {
        const w=await wait(()=>widget(name),'table '+name);
        (await wait(()=>all('.o_field_x2many_list_row_add button',w)[0],'add row '+name)).click();await pause(300);
        return await wait(()=>all('.o_selected_row',w)[0] || all('.o_data_row',w).at(-1),'new row '+name);
    };
    const editCell = async (row,name,value,kind='input') => {
        (await wait(()=>row.querySelector('td[name="'+name+'"]'),'cell '+name)).click();await pause(180);
        if(kind==='relation')await relation(name,value,row);
        else if(kind==='select')await select(name,value,row);
        else await input(name,value,row);
    };
    const upload = async (name,filename,text,type='text/plain') => {
        const el=await wait(()=>widget(name)?.querySelector('input[type="file"]'),'upload '+name);
        const files=new DataTransfer();files.items.add(new File([text],filename,{type}));
        el.files=files.files;el.dispatchEvent(new Event('change',{bubbles:true}));await pause(400);
    };
    const account='SYNTHETIC new customer account';
    const sku='CUSTOMER-SKU-001';
    const shipmentReference='SYNTHETIC-CUSTOMER-END-TO-END';
    step('Find application configuration; create seller account');
    (await wait(()=>all('.o_navbar_apps_menu button')[0],'application launcher')).click();
    (await wait(()=>all('.o_app[data-menu-xmlid="gt_amazon_fba_inbound_shortages.menu_root"]')[0],'Amazon FBA application')).click();
    await wait(()=>document.querySelectorAll('.gt_card').length>20,'application dashboard');
    (await wait(()=>all('[data-menu-xmlid="gt_amazon_fba_inbound_shortages.menu_configuration"]')[0],'Configuration menu')).click();
    (await wait(()=>all('[data-menu-xmlid="gt_amazon_fba_inbound_shortages.menu_accounts"]')[0],'Seller Accounts menu')).click();
    (await wait(()=>all('.o_list_button_add')[0],'New seller account')).click();await pause(350);
    await input('name',account);await input('seller_identifier','SYNTHETIC-CUSTOMER-001');
    await relation('country_id','United States');await input('marketplace_identifier','SYNTHETIC-US-UI');
    await relation('currency_id',f.currency);await relation('dispatch_type_id',f.dispatch_type);
    await relation('dispatch_location_id',f.destination);await check('recovery_allow_self_approval');await save();
    const accountId=await recordId('gt.fba.account');
    step('Configure exact merchant SKU/FNSKU mapping');
    await open('gt.fba.sku.map');await relation('account_id',account);await relation('product_id',f.product);
    await input('merchant_sku',sku);await input('fnsku','CUSTOMER-FNSKU-001');await save();
    step('Create generic cumulative receipt profile');
    await open('gt.fba.import.profile');await input('name','SYNTHETIC customer generic CSV');
    await relation('account_id',account);await save();
    step('Create shipment and select an actually completed stock transfer');
    await open('gt.fba.shipment');await input('amazon_shipment_id',shipmentReference);
    await relation('account_id',account);await relation('warehouse_id',f.warehouse);
    await input('dispatch_date','12/01/2026');await save();const shipmentId=await recordId('gt.fba.shipment');
    await tab('Dispatch Sources');let row=await addRow('source_ids');await relation('picking_id',f.picking,row);await save();
    await click('action_generate_lines');await tab('Shipment Lines');
    await click('action_review_cost');await wait(()=>document.querySelector('.modal'),'cost review dialog');
    await input('cost_review_note','SYNTHETIC customer guide: reviewed USD 5 frozen estimated unit cost');
    await click('action_approve_cost');
    if(document.querySelector('.modal')){await save();all('.modal .btn-close')[0]?.click();await pause(250);}
    step('Create carton contents matching the actual dispatched SKU quantity');
    await open('gt.fba.carton');await relation('shipment_id',shipmentReference);await input('identifier','CUSTOMER-CARTON-001');
    await input('tracking_reference','SYNTHETIC-TRACK-001');row=await addRow('content_ids');
    await relation('shipment_line_id',sku,row);await input('quantity',10,row);await save();
    await open('gt.fba.shipment',shipmentId);await click('action_prepare_dispatch');await click('action_freeze_dispatch');
    await wait(()=>document.querySelector('.o_arrow_button_current')?.innerText.includes('Dispatch Frozen'),'frozen dispatch');
    step('Verify receiving provenance and closed receiving status');
    await click('action_verify_amazon_status');await select('status','closed');
    await input('provenance','SYNTHETIC customer QA observation, not an actual Amazon response');await click('action_verify');
    step('Obtain the generic template; upload, preview and validate receipt data');
    await click('action_import_receipt');await relation('profile_id','SYNTHETIC customer generic CSV');
    if(!scope().querySelector('a[download="golok_receipt.csv"]'))throw new Error('Customer CSV template link missing');
    await upload('upload','SYNTHETIC-customer-receipt.csv','Shipment ID,Merchant SKU,Received Quantity,Report Timestamp\n'+shipmentReference+',CUSTOMER-ALIAS,6,2026-12-01T12:00:00Z\n','text/csv');
    await click('action_preview');await click('action_validate');
    step('Resolve an unknown SKU using an explicit frozen dispatch identity');
    await tab('SKU Exceptions');await click('action_propose');await relation('product_id',f.product);
    await relation('shipment_line_id',sku);await input('reason','SYNTHETIC reviewed alias from source document against exact dispatch SKU');
    await click('action_approve');
    await open('gt.fba.shipment',shipmentId);await click('action_receipt_imports');
    (await wait(()=>all('.o_data_row')[0]?.querySelector('.o_data_cell'),'source import row')).click();await pause(300);
    await click('action_apply');
    step('Review SKU discrepancy and mark the internal investigation ready');
    await open('gt.fba.shipment',shipmentId);await click('action_reconcile_current_receipt');
    await click('action_review');await select('decision','ready');await input('notes','SYNTHETIC customer reviewed four missing units and source coverage');
    await click('action_record');
    step('Configure and verify a clearly synthetic marketplace policy and mandatory evidence');
    await open('gt.fba.policy');await input('name','SYNTHETIC UI POLICY — NOT AMAZON RULES');
    await input('marketplace_identifier','SYNTHETIC-US-UI');await relation('account_id',account);
    await input('revision','UI-QA-1');await input('effective_start','01/01/2026');
    await input('source_reference','SYNTHETIC customer test policy only; no official Amazon policy represented');
    await input('source_url','https://example.invalid/synthetic-customer-policy');
    await select('anchor_type','dispatch');await input('latest_offset',90);
    row=await addRow('requirement_ids');await input('name','SYNTHETIC required ownership document',row);
    await select('category','ownership',row);await save();await click('action_verify_policy');
    await open('gt.fba.shipment',shipmentId);await click('action_prepare_claim');const claimId=await recordId('gt.fba.claim');
    await relation('manager_id',f.manager);await save();
    await tab('Investigation Notes');await input('investigation_notes','SYNTHETIC customer investigated 10 dispatched / 6 received, four missing units at USD 5');await save();
    await tab('Eligibility and Deadline');await click('action_configure_deadline');
    await input('date','12/01/2026');await input('reason','SYNTHETIC verified completed stock dispatch anchor');await click('action_execute');
    step('Upload original evidence, authorize external sharing and verify the mandatory scope');
    await open('gt.fba.evidence');await relation('claim_id',shipmentReference);
    await select('category','ownership');await input('title','SYNTHETIC customer ownership proof');
    await input('source','SYNTHETIC QA document; no actual customer invoice');await check('external_share');
    await upload('upload','SYNTHETIC-ownership.txt','SYNTHETIC CUSTOMER DOCUMENT\nOwnership proof used only in local QA.\n');
    await save();await click('action_verify_evidence');let evidenceName=widget('name').innerText.trim();
    await open('gt.fba.claim',claimId);await tab('Evidence Checklist');
    row=await wait(()=>all('.o_data_row',widget('checklist_ids'))[0],'mandatory checklist row');
    await editCell(row,'evidence_ids',evidenceName,'relation');await save();await click('action_verify_requirement');
    await tab('Shortage Lines');row=all('.o_data_row',widget('line_ids'))[0];await editCell(row,'approved_qty',4);await save();
    step('Submit internal review, approve immutable revision and generate PDF/evidence ZIP');
    await click('action_submit_for_review');await click('action_approve_claim');
    await click('action_generate_claim_pdf');await pause(700);
    await open('gt.fba.claim',claimId);await click('action_export_claim_package');await pause(700);
    await open('gt.fba.claim',claimId);await tab('Export History');
    if(all('.o_data_row',widget('export_ids')).length<2)throw new Error('PDF/ZIP export history missing');
    step('Manually record the external Amazon case and response; assign follow-up');
    await click('action_record_external_submission');await input('case_id','SYNTHETIC-CASE-UI-001');
    await input('reason','SYNTHETIC manual submission observation — not sent to Amazon');await click('action_execute');
    await click('action_record_response');await select('external_status','review');
    await input('external_reference','SYNTHETIC-RESPONSE-UI-001');await input('reason','SYNTHETIC external case under review');await click('action_execute');
    await click('action_schedule_followup');await input('reason','SYNTHETIC customer follow-up');
    await input('next_followup','12/10/2026');await click('action_execute');
    step('Record an additional-evidence request and preserve original submitted history');
    await click('action_request_additional_evidence');
    await input('reason','SYNTHETIC customer additional source');await input('external_reference','SYNTHETIC-REQUEST-UI-001');
    await select('requested_category','additional');await input('next_followup','12/10/2026');await click('action_execute');
    await open('gt.fba.evidence');await relation('claim_id',shipmentReference);await select('category','additional');
    await input('title','SYNTHETIC response and recovery source');await input('source','SYNTHETIC QA case response, inventory/cash references and correction basis; no real Amazon correspondence');
    await check('external_share');await upload('upload','SYNTHETIC-case-recovery-source.txt',
        'SYNTHETIC QA ONLY\nCase SYNTHETIC-CASE-UI-001: one found unit, two distinct cash units for USD 9; reverse one cash unit and USD 4. Later receipt 7 includes the same found unit. No additional allocation.\n');
    await save();await click('action_verify_evidence');evidenceName=widget('name').innerText.trim();
    await open('gt.fba.claim',claimId);await tab('Evidence Checklist');
    row=await wait(()=>all('.o_data_row',widget('checklist_ids')).find(e=>e.textContent.includes('SYNTHETIC customer additional source')),'additional checklist row');
    await editCell(row,'evidence_ids',evidenceName,'relation');await save();
    row=await wait(()=>all('.o_data_row',widget('checklist_ids')).find(e=>e.textContent.includes('SYNTHETIC customer additional source')),'saved additional checklist row');
    await click('action_verify_requirement',row);
    await click('action_approve_supplement');await click('action_export_claim_package');
    await open('gt.fba.claim',claimId);await click('action_record_supplement');
    await input('external_reference','SYNTHETIC-SUPPLEMENT-UI-001');await input('reason','SYNTHETIC manually recorded supplemental source provision');await click('action_execute');
    step('Record inventory recovery with exact submitted SKU allocation');
    await click('action_record_inventory_recovery');await tab('Transaction Information');
    await input('external_reference','SYNTHETIC-FOUND-UI-001');await input('source','SYNTHETIC verified physically found unit');
    await tab('Recovery Lines');row=await addRow('line_ids');await relation('claim_line_id',sku,row);
    await input('quantity',1,row);await input('source_line_reference','SYNTHETIC-FOUND-LINE-001',row);
    await input('explanation','SYNTHETIC distinct recovered unit',row);
    await tab('Evidence Documents');
    const add=all('.o_field_x2many_list_row_add button',widget('evidence_ids'))[0];if(add)add.click();
    await pause(300);(await wait(()=>all('.modal .o_data_row').find(e=>e.textContent.includes(evidenceName))?.querySelector('.o_data_cell'),'recovery evidence')).click();
    const choose=all('.modal button').find(e=>e.textContent.trim().startsWith('Select'));if(choose)choose.click();
    await wait(()=>!all('.modal').length,'selected recovery evidence');await pause(300);
    await save();await click('action_submit_for_verification');await click('action_verify_recovery');await click('action_post_recovery');
    step('Record partial cash reimbursement and a partial reversal');
    await open('gt.fba.claim',claimId);await click('action_record_cash_reimbursement');await input('amount',9);
    await tab('Transaction Information');await input('external_reference','SYNTHETIC-CASH-UI-001');await input('source','SYNTHETIC independent reimbursement units');
    await tab('Recovery Lines');row=await addRow('line_ids');await relation('claim_line_id',sku,row);
    await input('quantity',2,row);await input('cash_amount',9,row);await input('source_line_reference','SYNTHETIC-CASH-LINE-001',row);
    await input('explanation','SYNTHETIC two cash units distinct from found unit',row);
    await tab('Evidence Documents');all('.o_field_x2many_list_row_add button',widget('evidence_ids'))[0].click();await pause(300);
    (await wait(()=>all('.modal .o_data_row').find(e=>e.textContent.includes(evidenceName))?.querySelector('.o_data_cell'),'cash evidence')).click();
    const chooseCash=all('.modal button').find(e=>e.textContent.trim().startsWith('Select'));if(chooseCash)chooseCash.click();
    await wait(()=>!all('.modal').length,'selected cash evidence');await pause(300);
    await save();await click('action_submit_for_verification');await click('action_verify_recovery');await click('action_post_recovery');
    await click('action_reverse_recovery');await input('amount',4);await tab('Transaction Information');
    await input('external_reference','SYNTHETIC-REVERSE-UI-001');await input('source','SYNTHETIC partial cash correction');
    await tab('Reversal History');await input('reversal_reason','SYNTHETIC reverse one unit and USD 4');
    await tab('Recovery Lines');row=await addRow('line_ids');await relation('claim_line_id',sku,row);
    await input('quantity',1,row);await input('cash_amount',4,row);await relation('original_line_id','SYNTHETIC-CASH-LINE-001',row);
    await input('source_line_reference','SYNTHETIC-REVERSE-LINE-001',row);await input('explanation','SYNTHETIC documented partial reversal',row);
    await tab('Evidence Documents');all('.o_field_x2many_list_row_add button',widget('evidence_ids'))[0].click();await pause(300);
    (await wait(()=>all('.modal .o_data_row').find(e=>e.textContent.includes(evidenceName))?.querySelector('.o_data_cell'),'reversal evidence')).click();
    const chooseReverse=all('.modal button').find(e=>e.textContent.trim().startsWith('Select'));if(chooseReverse)chooseReverse.click();
    await wait(()=>!all('.modal').length,'selected reversal evidence');await pause(300);
    await save();await click('action_submit_for_verification');await click('action_verify_recovery');await click('action_post_recovery');
    step('Review later receipt candidates/conflicts and administratively resolve remaining units');
    await open('gt.fba.shipment',shipmentId);await click('action_import_receipt');await relation('profile_id','SYNTHETIC customer generic CSV');
    await upload('upload','SYNTHETIC-customer-later.csv','Shipment ID,Merchant SKU,Received Quantity,Report Timestamp\n'+shipmentReference+','+sku+',7,2026-12-02T12:00:00Z\n','text/csv');
    await click('action_preview');await click('action_validate');await click('action_apply');
    await open('gt.fba.claim',claimId);await click('action_review_later_receipts');
    (await wait(()=>all('.o_data_row')[0]?.querySelector('.o_data_cell'),'actual recovery conflict')).click();await pause(350);
    await click('action_review');await input('reason','SYNTHETIC reviewed exact receipt/cash sources: receipt includes the previously posted found unit; no additional allocation');
    await relation('evidence_ids',evidenceName);await click('action_execute');
    await open('gt.fba.claim',claimId);await click('action_review_material_change');
    await input('reason','SYNTHETIC reviewed later receipt against unchanged submitted baseline and resolved overlap');await click('action_execute');
    await open('gt.fba.claim',claimId);await click('action_close_with_unrecovered_units');
    await input('reason','SYNTHETIC administrative closure with two unresolved units; no recovery fabricated');await click('action_execute');
    step('Review live operational dashboard and reporting menus');
    for(const xmlid of ['action_shortage_analysis','action_claim_analysis','action_deadlines','action_recovery_analysis'])await menu(xmlid);
    await menu('action_dashboard');await wait(()=>document.querySelectorAll('.gt_card').length>20,'live dashboard metrics');
    step('Complete — native UI only; no business mutation via test RPC');
    XMLHttpRequest.prototype.send=nativeSend;
    console.log('test successful');
})();
