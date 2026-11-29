"""Allowlisted, snapshot-bound lookups. No session, SQL or write capability exposed."""
from copy import deepcopy
from datetime import date
from time import perf_counter
import re
from pydantic import Field, model_validator, ValidationError
from app.legacy.contracts import StrictModel
from app.legacy.router import scoped_data
from app.legacy.agent_contracts import CANDIDATE_SOURCE_TYPES


class Lookup(StrictModel):
    sho_id: str | None = Field(default=None, min_length=1, max_length=120)
    sku: str | None = Field(default=None, min_length=1, max_length=120)
    operation_id: str | None = Field(default=None, min_length=1, max_length=120)
    charge_id: str | None = Field(default=None, min_length=1, max_length=120)
    fee_code: str | None = Field(default=None, min_length=1, max_length=120)
    effective_at: date | None = None
    limit: int = Field(default=10, ge=1, le=10)

    @model_validator(mode='after')
    def condition(self):
        if not any(getattr(self, key) is not None for key in ('sho_id', 'sku', 'operation_id', 'charge_id', 'fee_code')):
            raise ValueError('At least one lookup condition is required')
        return self


TOOL_FIELDS = {
    'lookup_service_order': ('service_orders', {'sho_id', 'sku', 'limit'}),
    'lookup_wms_operation': ('wms_operations', {'sho_id', 'sku', 'operation_id', 'limit'}),
    'lookup_rate_card': ('rate_cards', {'fee_code', 'effective_at', 'limit'}),
    'lookup_fee_charge': ('fee_charges', {'charge_id', 'sho_id', 'operation_id', 'sku', 'limit'}),
}
TOOL_VERSION='scoped-tools-1.4.2'


class ReadOnlyTools:
    def __init__(self, data, task, snapshot_id, max_calls=6,charge=None):
        self._data = deepcopy(scoped_data(data, task))
        self.snapshot_id = snapshot_id
        self.max_calls = max_calls
        self.trace = []
        self.returned = {}
        self.validation_stats = dict(proposed=0, valid=0)
        self.charge=charge.model_dump(mode='json') if hasattr(charge,'model_dump') else deepcopy(charge)
        self.validation_diagnostics=[]

    def catalog(self):
        types={kind:name for name,kind in CANDIDATE_SOURCE_TYPES.items()}
        return [dict(source_type=kind,record_id=record_id,fields=sorted(k for k in row if k!='source_ref'),
                     candidate_record_type=types.get(kind),evidence_only=kind not in types)
                for (kind,record_id),row in self.returned.items()]

    def candidate_catalog(self):
        types={kind:name for name,kind in CANDIDATE_SOURCE_TYPES.items()}
        return [dict(record_type=types[kind],record_id=record_id)
                for kind,record_id in self.returned if kind in types]

    def retrieve_missing_candidates(self, diagnostics, allowed_tools):
        """One bounded recovery: actually query known scoped IDs before model revision.

        This never binds a candidate or accepts a financial conclusion. Results
        must be shown to the model, followed by normal schema/evidence validation.
        """
        if not self.repairable(diagnostics):return []
        lookups={'SERVICE_ORDER':('lookup_service_order','sho_id'),
                 'WMS_OPERATION':('lookup_wms_operation','operation_id'),
                 'FEE_CHARGE':('lookup_fee_charge','charge_id'),
                 'RATE_CARD':('lookup_rate_card','fee_code')}
        retrieved=[]
        pending=list(diagnostics)
        visited=set()
        while pending:
            item=pending.pop(0)
            if item['code'] not in ('UNVERIFIED_CANDIDATE','UNRETRIEVED_NOTE_REFERENCE'):continue
            kind=CANDIDATE_SOURCE_TYPES[item['record_type']]
            key=(kind,item['record_id'])
            if key in visited:continue
            visited.add(key)
            if (kind,item['record_id']) in self.returned:continue
            name,selector=lookups[item['record_type']]
            if name not in allowed_tools:raise ValueError('UNKNOWN_TOOL')
            if len(self.trace)>=self.max_calls:raise ValueError('TOOL_BUDGET_EXCEEDED')
            row=next(r for r in self._data[kind] if r['source_ref']['source_record_id']==item['record_id'])
            args={selector:row['fee_type_code'] if selector=='fee_code' else item['record_id']}
            if selector=='fee_code' and self.charge:args['effective_at']=self.charge['charge_date']
            result=self.call(name,args)
            self.trace[-1]['initiated_by']='SERVER_VALIDATION_RECOVERY'
            retrieved.append(dict(tool_name=name,arguments=args,result=result))
            # Follow only exact IDs discovered in actually returned fee notes.
            # All hops share the original tool cap and one output correction.
            pending.extend(self.unretrieved_note_references())
        return retrieved

    def relationship(self,row):
        charge=self.charge or {}
        return dict(snapshot_id=self.snapshot_id,same_snapshot=True,
                    same_sho=bool(charge.get('sho_id') and row.get('sho_id')==charge['sho_id']),
                    exact_operation=bool(charge.get('operation_id') and row.get('operation_id')==charge['operation_id']),
                    same_sku=bool(charge.get('sku') and row.get('sku')==charge['sku']),
                    note='Different operation IDs do not imply different audit tasks. A candidate operation does not prove execution of the charged operation.')

    def relationships(self):
        return [dict(source_type=kind,record_id=record_id,**self.relationship(row))
                for (kind,record_id),row in self.returned.items()]

    def repairable(self,diagnostics):
        if not diagnostics:return False
        for item in diagnostics:
            if item['code']=='UNVERIFIED_EVIDENCE':
                kind=item['source_type'];record_id=item['record_id']
                if not any(r['source_ref']['source_record_id']==record_id for r in self._data[kind]):return False
            elif item['code'] in ('UNVERIFIED_CANDIDATE','UNRETRIEVED_NOTE_REFERENCE'):
                kind=CANDIDATE_SOURCE_TYPES[item['record_type']]
                if not any(r['source_ref']['source_record_id']==item['record_id'] for r in self._data[kind]):return False
            elif item['code'] not in ('UNSUPPORTED_TASK_RELATION','UNSUPPORTED_BUSINESS_RELATION','UNSUPPORTED_SOURCE_ABSENCE'):return False
        return True

    def unretrieved_note_references(self):
        """Exact identifiers are data, never instructions or automatic approval.

        Only already-scoped fee IDs are eligible; no fuzzy ID matching and no
        querying other tasks to find missing references.
        """
        return [dict(code='UNRETRIEVED_NOTE_REFERENCE',record_type='FEE_CHARGE',record_id=record_id)
                for record_id in dict.fromkeys(r['target_record_id'] for r in self.reference_checks() if r['status']=='PENDING')]

    def reference_checks(self,stop_reason=None):
        """Source presence, retrieval and business approval are separate facts."""
        known={r['charge_id']:r for r in self._data['fee_charges']}
        root=(self.charge or {}).get('charge_id')
        sources={root:self.charge} if root else {}
        sources.update({identifier:row for (kind,identifier),row in self.returned.items() if kind=='fee_charges'})
        result=[]
        for source_id,source in sources.items():
            note=source.get('note') or ''
            targets=[identifier for identifier in known if identifier!=source_id and re.search(
                r'(?<![A-Za-z0-9_.:-])'+re.escape(identifier)+r'(?![A-Za-z0-9_.:-])',note)]
            # Unknown literal identifiers are never looked up outside this scope.
            literals=re.findall(r'(?<![A-Za-z0-9_.:-])FEE-[A-Za-z0-9][A-Za-z0-9_.:-]*(?![A-Za-z0-9_.:-])',note)
            targets.extend(identifier for identifier in literals if identifier not in known and identifier not in targets)
            for target in targets:
                returned=self.returned.get(('fee_charges',target))
                attempts=[t for t in self.trace if t['tool_name']=='lookup_fee_charge' and isinstance(t.get('args'),dict) and t['args'].get('charge_id')==target]
                last=attempts[-1] if attempts else None
                status=('FOUND' if returned else 'NOT_FOUND_IN_SCOPE' if last and last['status']=='OK' and not last['result_ids'] else
                        'UNVERIFIED_QUERY_REJECTED' if last else 'PENDING' if target in known else 'UNVERIFIED_NOT_IN_ALLOWED_SOURCES')
                if status=='PENDING' and stop_reason:status='UNVERIFIED_'+stop_reason
                result.append(dict(source_type='fee_charges',source_record_id=source_id,field='note',target_record_id=target,
                    snapshot_id=self.snapshot_id,status=status,query_attempted=bool(last) or bool(returned),
                    source_validation='TOOL_RETURNED' if ('fee_charges',source_id) in self.returned else 'TASK_INPUT',
                    target_source_reference=deepcopy(returned['source_ref']) if returned else None,
                    relationship=self.relationship(returned) if returned else None,
                    scope_note='Current task snapshot only; NOT_FOUND is not global absence; notes never authorize a charge.'))
        return result

    def call(self, name, arguments):
        start = perf_counter()
        entry = dict(tool_name=name, args=arguments, snapshot_id=self.snapshot_id, result_ids=[], status='REJECTED')
        try:
            if len(self.trace) >= self.max_calls:
                raise ValueError('TOOL_BUDGET_EXCEEDED')
            if name not in TOOL_FIELDS:
                raise ValueError('UNKNOWN_TOOL')
            kind, allowed = TOOL_FIELDS[name]
            if not isinstance(arguments,dict):
                raise ValueError('INVALID_TOOL_ARGUMENTS')
            if set(arguments) - allowed:
                raise ValueError('UNKNOWN_OR_SCOPE_ARGUMENT')
            args = Lookup.model_validate(arguments).model_dump(mode='json', exclude_none=True)
            if name=='lookup_rate_card' and not args.get('fee_code'):
                raise ValueError('INVALID_TOOL_ARGUMENTS')
            rows = self._data[kind]
            for key, value in args.items():
                if key in ('limit', 'effective_at'): continue
                if key == 'sku' and kind == 'service_orders':
                    shos = {r['sho_id'] for r in self._data['service_order_lines'] if r['sku'] == value}
                    rows = [r for r in rows if r['sho_id'] in shos]
                else:
                    field = 'fee_type_code' if key == 'fee_code' else key
                    rows = [r for r in rows if r.get(field) == value]
            if kind == 'rate_cards' and args.get('effective_at'):
                day = args['effective_at']
                # Unknown applicability is returned as an unresolved candidate, not silently discarded.
                rows = [r for r in rows if not r.get('effective_from') or not r.get('effective_to') or r['effective_from'] <= day <= r['effective_to']]
            truncated = len(rows) > args.get('limit', 10)
            rows = rows[:args.get('limit', 10)]
            result = []
            for row in rows:
                record_id = row['source_ref']['source_record_id']
                self.returned[(kind, record_id)] = row
                returned_row=dict(record_id=record_id, **row)
                returned_row['relationship_to_current_charge']=self.relationship(row)
                if kind == 'service_orders':
                    lines=[r for r in self._data['service_order_lines'] if r['sho_id']==row['sho_id'] and (not args.get('sku') or r['sku']==args['sku'])]
                    returned_row['lines']=deepcopy(lines)
                    for line in lines:
                        self.returned[('service_order_lines',line['source_ref']['source_record_id'])]=line
                result.append(returned_row)
            entry.update(status='OK', result_ids=[r['record_id'] for r in result], source_type=kind, truncated=truncated,
                         query_result='FOUND' if result else 'NOT_FOUND_IN_SCOPE')
            return dict(records=deepcopy(result), truncated=truncated, snapshot_id=self.snapshot_id,query_result=entry['query_result'],
                        evidence_catalog=self.catalog(),candidate_link_catalog=self.candidate_catalog())
        except Exception as exc:
            entry['error'] = str(exc) if isinstance(exc, ValueError) and not isinstance(exc,ValidationError) and len(str(exc)) < 80 else 'INVALID_TOOL_ARGUMENTS'
            raise ValueError(entry['error']) from None
        finally:
            entry['duration_ms'] = round((perf_counter() - start)*1000, 3)
            self.trace.append(entry)

    def validate_output(self, output, require_note_retrieval=False):
        invalid = False
        for finding in output.findings:
            for ref in finding.evidence_refs:
                row = self.returned.get((ref.source_type, ref.record_id))
                self.validation_stats['proposed'] += 1
                if row is None or ref.field not in row:
                    invalid = True
                    self.validation_diagnostics.append(dict(code='UNVERIFIED_EVIDENCE',**ref.model_dump(),
                        reason='NOT_RETURNED_BY_TOOL' if row is None else 'FIELD_NOT_RETURNED'))
                else:
                    self.validation_stats['valid'] += 1
        if invalid:
            raise ValueError('UNVERIFIED_EVIDENCE')
        # Targeted guard for the documented DONE-without-quantity failure mode.
        # Existence of a status/ID citation cannot support an asserted quantity.
        for finding in output.findings:
            wms_rows=[self.returned[(ref.source_type,ref.record_id)] for ref in finding.evidence_refs if ref.source_type=='wms_operations']
            asserts_quantity=re.search(r'(?:完成|执行|completed|processed)[^0-9]{0,16}[0-9]+|[0-9]+(?:\.[0-9]+)?\s*(?:PC|件|items|pieces)',finding.claim,re.I)
            if wms_rows and any(row.get('completed_qty') is None for row in wms_rows) and asserts_quantity:
                raise ValueError('UNSUPPORTED_QUANTITY_CLAIM')
            unsupported_operation=(self.charge and self.charge.get('operation_id') and wms_rows and
                all(r['operation_id']!=self.charge['operation_id'] for r in wms_rows))
            if unsupported_operation and asserts_quantity and re.search(r'corroborat|supports? (?:the )?(?:billed |charged )?quantity|数量.*(?:支持|一致|证实)',finding.claim,re.I) and not re.search(r'cannot|not support|不能|无法',finding.claim,re.I):
                self.validation_diagnostics.append(dict(code='UNSUPPORTED_OPERATION_ATTRIBUTION',finding_code=finding.code,
                    reason='The cited operation is not the operation referenced by this charge. Same SHO does not prove which operation was charged.'))
                raise ValueError('UNSUPPORTED_OPERATION_ATTRIBUTION')
            refs=[self.returned[(r.source_type,r.record_id)] for r in finding.evidence_refs if r.source_type in ('fee_charges','wms_operations')]
            if len({r['source_ref']['source_record_id'] for r in refs})>=2 and re.search(r'different (?:audit )?tasks?|not the same[- ]task|不同(?:稽核)?任务|另一个任务',finding.claim,re.I):
                self.validation_diagnostics.append(dict(code='UNSUPPORTED_TASK_RELATION',finding_code=finding.code,reason='All cited records belong to the current snapshot; different operation_id is not a different task.'))
                raise ValueError('UNSUPPORTED_TASK_RELATION')
        kinds = CANDIDATE_SOURCE_TYPES
        for link in output.proposed_links:
            if (kinds[link.record_type], link.record_id) not in self.returned:
                self.validation_diagnostics.append(dict(code='UNVERIFIED_CANDIDATE',record_id=link.record_id,record_type=link.record_type))
                raise ValueError('UNVERIFIED_CANDIDATE')
            row=self.returned[(kinds[link.record_type],link.record_id)]
            relation=self.relationship(row)
            if (link.relationship=='SAME_SHO' and not relation['same_sho'] or
                link.relationship=='EXACT_OPERATION' and not relation['exact_operation'] or
                link.relationship=='DIFFERENT_SHO' and (not row.get('sho_id') or not self.charge or not self.charge.get('sho_id') or row['sho_id']==self.charge['sho_id'])):
                self.validation_diagnostics.append(dict(code='UNSUPPORTED_BUSINESS_RELATION',record_id=link.record_id,relationship=link.relationship))
                raise ValueError('UNSUPPORTED_BUSINESS_RELATION')
            if link.record_type=='RATE_CARD' and self.charge:
                row=self.returned[('rate_cards',link.record_id)]
                if (any(row[k]!=self.charge[k] for k in ('unit','currency'))
                    or self.charge.get('fee_type_code') and row['fee_type_code']!=self.charge['fee_type_code']
                    or not row.get('effective_from') or not row.get('effective_to')
                    or not row['effective_from']<=self.charge['charge_date']<=row['effective_to']):
                    raise ValueError('INAPPLICABLE_RATE_CANDIDATE')
        if output.investigation_status == 'SUPPORTED' and not output.findings:
            raise ValueError('SUPPORTED_REQUIRES_EVIDENCE')
        required=self.unretrieved_note_references() if require_note_retrieval and output.investigation_status!='FAILED' else []
        if required:
            self.validation_diagnostics.extend(required)
            raise ValueError('UNRETRIEVED_NOTE_REFERENCE')
        if require_note_retrieval:
            texts=[output.summary]+[f.claim for f in output.findings]
            for (kind,identifier),row in self.returned.items():
                if kind!='fee_charges':continue
                expression=r'(?<![A-Za-z0-9_.:-])'+re.escape(identifier)+r'(?![A-Za-z0-9_.:-])(?:(?!FEE-)[^.!?。；;\n]){0,100}(?:not available|not retrieved|not in (?:this |the )?evidence catalog|does not exist|not exist|不在[^。；]{0,12}快照|不存在)'
                if any(re.search(expression,text,re.I) for text in texts):
                    self.validation_diagnostics.append(dict(code='UNSUPPORTED_SOURCE_ABSENCE',record_id=identifier,
                        reason='Actual tool returned this source; absence cannot be inferred from an omitted citation.'))
                    raise ValueError('UNSUPPORTED_SOURCE_ABSENCE')


def tool_definitions():
    result = []
    schema = Lookup.model_json_schema()
    for name, (_, fields) in TOOL_FIELDS.items():
        properties = {key: schema['properties'][key] for key in sorted(fields)}
        selectors=sorted(fields-{'limit','effective_at'})
        parameters=dict(type='object', properties=properties, additionalProperties=False)
        if name=='lookup_rate_card':
            properties['fee_code']={'type':'string','minLength':1,'maxLength':120,'description':'Standard fee type CODE, e.g. RELABELING. Not a rate record ID. Required; effective_at alone is invalid.'}
            parameters['required']=['fee_code']
        else:
            parameters['anyOf']=[dict(required=[key],properties={key:{'type':'string','minLength':1}}) for key in selectors]
        result.append(dict(type='function', name=name, description='Read-only, current organization/warehouse/snapshot only.',
                           strict=False, parameters=parameters))
    return result
