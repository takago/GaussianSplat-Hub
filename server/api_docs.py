"""Document the existing wire contract without response filtering or DB changes."""
from fastapi.openapi.utils import get_openapi


def obj(properties, required=(), **kw):
    return {'type':'object','properties':properties,'required':list(required),**kw}


def ref(name):return {'$ref':'#/components/schemas/'+name}
def arr(items):return {'type':'array','items':items}
def enum(*values):return {'type':'string','enum':list(values)}
def nullable(schema):return {'anyOf':[schema,{'type':'null'}]}
S={'type':'string'}; I={'type':'integer'}; B={'type':'boolean'}; N={'type':'number'}
UUID={'type':'string','format':'uuid'}; SHA={'type':'string','pattern':'^[0-9a-f]{64}$'}
KIND=enum('scene','object'); FORMAT=enum('spz','glb')

SCHEMAS={
 'AssetDescriptor':obj({'filename':S,'bytes':{'type':'integer','minimum':1},'sha256':SHA,'media_type':S},('filename','bytes','sha256','media_type')),
 'ContentManifest':obj({'schema':{'type':'string','const':'gaussiansplat.manifest.v1'},'id':UUID,'kind':KIND,'revision':I,'name':S,'description':S,'tags':arr(S),'created_at':{'type':'string','format':'date-time'},'source_format':S,'viewer_baseline':S,'format':FORMAT,'gaussian_count':I,'animated':B,'files':obj({'content':ref('AssetDescriptor'),'camera':ref('AssetDescriptor'),'thumbnail':ref('AssetDescriptor')},('content',))},('schema','id','kind','name','format','files'),additionalProperties=True),
 'ContentEnvelope':obj({'manifest':ref('ContentManifest'),'signature':nullable(S)},('manifest','signature')),
 'ContentPage':obj({'items':arr(ref('ContentEnvelope')),'total':I,'limit':I,'offset':I},('items','total','limit','offset')),
 'HubHealth':obj({'status':S,'version':S},('status','version')),
 'HubInfo':obj({'version':S,'viewer_baseline':S,'signing':B,'public_read':B,'kid':nullable(SHA),'formats':arr(FORMAT),'conversion_available':B},('version','viewer_baseline','signing','public_read','kid','formats','conversion_available')),
 'SigningKey':obj({'alg':{'type':'string','const':'ES256'},'kid':SHA,'public_key_pem':S,'trust_note':S},('alg','kid','public_key_pem','trust_note')),
 'ModelDescriptor':obj({'id':S,'kind':KIND,'input':enum('image','text'),'format':FORMAT,'mock':B,'noncommercial':B,'spz_version':I,'parameters':nullable({'type':'object','additionalProperties':True})},('id','kind','input','format','mock','noncommercial'),additionalProperties=True),
 'GenerationService':obj({'id':UUID,'name':S,'url':S,'model':nullable(S),'models':arr(ref('ModelDescriptor')),'connection':enum('online','offline','error','unknown'),'online':B,'available':B,'registered':B,'last_checked_at':nullable(N),'last_discovered_at':nullable(N),'model_info_stale':B,'last_error':nullable(S),'allow_http':B,'verify_tls':B,'accept_noncommercial':B},('id','name','model','connection','online','available'),additionalProperties=True),
 'ServicePage':obj({'items':arr(ref('GenerationService'))},('items',)),
 'GeneratorChoice':obj({'verify_tls':B,'id':UUID,'model':S,'name':S,'kind':KIND,'input':enum('image','text'),'format':FORMAT,'available':B,'registered':B,'connection':enum('online','offline','error','unknown'),'online':B,'last_checked_at':nullable(N),'last_discovered_at':nullable(N),'model_info_stale':B,'last_error':nullable(S),'mock':B,'noncommercial':B,'parameters':nullable({'type':'object','additionalProperties':True})},('id','model','name','kind','input','format','available'),additionalProperties=True),
 'GeneratorChoices':obj({'enabled':B,'items':arr(ref('GeneratorChoice'))},('enabled','items')),
 'DiscoveryResult':obj({'items':arr(ref('ModelDescriptor'))},('items',),description='Allowlisted remote model metadata; no credential is returned.'),
 'JobResult':obj({'id':UUID,'kind':KIND,'format':FORMAT,'gaussian_count':nullable(I)},('id','kind','format','gaussian_count')),
 'GenerationJob':obj({'id':UUID,'service_id':nullable(UUID),'generator':S,'name':S,'parameters':{'type':'object','additionalProperties':True},'status':enum('queued','running','completed','failed','cancelled'),'phase':S,'created_at':N,'updated_at':N,'error':nullable(S),'result':nullable(ref('JobResult')),'source':obj({'prompt':S,'image_prompt':nullable(S),'image_service_id':UUID,'llm_service_id':nullable(UUID),'image_ready':B},('prompt','image_prompt','image_service_id','llm_service_id','image_ready'))},('id','service_id','generator','name','parameters','status','phase','created_at','updated_at','error','result')),
 'JobPage':obj({'items':arr(ref('GenerationJob')),'total':I},('items','total')),
 'Deleted':obj({'deleted':UUID},('deleted',)),
 'AIServicePublic':obj({'id':UUID,'name':S,'kind':enum('llm','image','panorama'),'base_url':S,'model':S,'allow_http':B,'verify_tls':B,'timeout_seconds':I,'size':S,'response_format':enum('auto','b64_json','url'),'reasoning_effort':enum('auto','none','low','medium','high'),'has_api_key':B,'projection':nullable(S)},('id','name','kind','base_url','model','allow_http','verify_tls','timeout_seconds','size','response_format','reasoning_effort','has_api_key','projection')),
 'AIServicePage':obj({'items':arr(ref('AIServicePublic')),'roles':obj({r:nullable(UUID) for r in ('hub_llm','art_llm','object_image','scene_image')})},('items','roles')),
 'AIServiceProbe':obj({'status':S,'model_listed':B,'note':S,'mode':enum('models','inference'),'elapsed_ms':I},('status','note','mode','elapsed_ms')),
 'PlaygroundChat':obj({'text':S,'model':S,'reasoning_effort':enum('auto','none','low','medium','high'),'elapsed_ms':I},('text','model','reasoning_effort','elapsed_ms')),
 'AIRole':obj({'role':S,'service_id':nullable(UUID)},('role','service_id')),
 'HubError':obj({'detail':{'anyOf':[S,arr(obj({'loc':arr({'anyOf':[S,I]}),'type':S,'msg':S},('loc','type','msg')))]}},('detail',)),
}

# path, verb, operation ID, tag, summary, response schema, errors, public-read eligible
OPS=[
 ('/health','get','getHealth','System','Liveness and running Hub version','HubHealth',(),False),
 ('/v1/info','get','getHubInfo','System','Hub capabilities','HubInfo',(401,),True),
 ('/v1/signing-key','get','getSigningKey','System','Public ES256 key for signed content (pin independently; 404 if none)','SigningKey',(401,404),True),
 ('/v1/{kind}','get','listContents','Contents','List or search catalogue by literal name substring','ContentPage',(401,404,422),True),
 ('/v1/{kind}','post','uploadContent','Contents','Upload SPZ/GLB or convert RDF PLY/SPLAT','ContentEnvelope',(401,404,409,413,415,422,503),False),
 ('/v1/{kind}/{id}','get','getContent','Contents','Get manifest and optional JWS','ContentEnvelope',(401,404,422),True),
 ('/v1/{kind}/{id}/{asset}','get','downloadAsset','Contents','Download raw asset bytes; verify manifest hash',None,(401,404,422,503),True),
 ('/v1/{kind}/{id}/edit','post','editContent','Contents','Edit metadata using current revision','ContentEnvelope',(401,404,409,413,422,503),False),
 ('/v1/{kind}/{id}','delete','deleteContent','Contents','Delete content and its files','Deleted',(401,404,422),False),
 ('/v1/services','get','listServices','Services','List registered generator services (no API keys)','ServicePage',(401,),False),
 ('/v1/services/discover','post','discoverService','Services','Probe an administrator-configured generator origin','DiscoveryResult',(401,413,422,502),False),
 ('/v1/services','post','registerService','Services','Register generator service','GenerationService',(401,409,413,422,429,502),False),
 ('/v1/services/{id}/settings','post','editService','Services','Edit idle generator registration without changing its ID','GenerationService',(401,404,409,413,422),False),
 ('/v1/services/{id}/test','post','testService','Services','Diagnose a registered service and refresh validated model information','GenerationService',(401,404,413,422),False),
 ('/v1/services/{id}','delete','deleteService','Services','Remove registration (not remote container)','Deleted',(401,404,409,422),False),
 ('/v1/ai-services','get','listAIServices','AI Services','List external AI services and role assignments (never credentials)','AIServicePage',(401,),False),
 ('/v1/ai-services','post','registerAIService','AI Services','Register external OpenAI-compatible endpoint (administrator only)','AIServicePublic',(401,413,422,429),False),
 ('/v1/ai-services/{id}/settings','post','editAIService','AI Services','Edit idle external AI registration; null API key retains existing key','AIServicePublic',(401,404,409,413,422),False),
 ('/v1/ai-services/{id}/settings/test','post','testAIServiceEdit','AI Services','Probe edited settings without saving','AIServiceProbe',(401,404,413,422,429,502),False),
 ('/v1/ai-services/{id}/test','post','testAIService','AI Services','Probe model list (default) or explicitly request inference','AIServiceProbe',(401,404,413,422,429,502),False),
 ('/v1/ai-services/test','post','testAIServiceDraft','AI Services','Test proposed AI service without registering (inference opt-in)','AIServiceProbe',(401,413,422,429,502),False),
 ('/v1/ai-services/{id}/playground/chat','post','playgroundChat','AI Services','Test a registered LLM with a prompt; no catalogue or job saved','PlaygroundChat',(401,404,413,422,429,502),False),
 ('/v1/ai-services/{id}/playground/image','post','playgroundImage','AI Services','Generate one validated test image; no catalogue or job saved',None,(401,404,413,422,429,502),False),
 ('/v1/ai-services/{id}/effort','post','setAIServiceEffort','AI Services','Set LLM reasoning effort while idle','AIServicePublic',(401,404,409,413,422),False),
 ('/v1/ai-services/{id}','delete','deleteAIService','AI Services','Delete unused, unassigned AI service','Deleted',(401,404,409,422),False),
 ('/v1/ai-roles/{role}','post','assignAIRole','AI Services','Assign or clear an AI role','AIRole',(401,404,413,422),False),
 ('/v1/generators','get','listGenerators','Generation','List registered model choices independently of connection freshness','GeneratorChoices',(401,),False),
 ('/v1/jobs','post','submitJob','Generation','Submit asynchronous image or text generation job','GenerationJob',(401,404,409,413,422,429,502,503),False),
 ('/v1/jobs','get','listJobs','Generation','List local job history','JobPage',(401,422),False),
 ('/v1/jobs/{id}','get','getJob','Generation','Get job state and completed result reference','GenerationJob',(401,404,422),False),
 ('/v1/jobs/{id}/input-image','get','downloadGeneratedInput','Generation','Download generated input image (private job data)',None,(401,404,422,503),False),
 ('/v1/jobs/{id}/cancel','post','cancelJob','Generation','Cancel queued/running job; remote cleanup may follow','GenerationJob',(401,404,409,413,422),False),
 ('/v1/jobs/{id}','delete','deleteJob','Generation','Remove terminal job history, not published content','Deleted',(401,404,409,422),False),
]
ERRORS={401:'Authentication required',404:'Resource not found',409:'Conflict',413:'Content-Length missing or request too large',415:'Unsupported media or model format',422:'Invalid request or unsupported parameters',429:'Capacity limit reached',502:'Generator connection failed',503:'Busy or stored asset unavailable'}
JOB_DESCRIPTION=('Select a service ID and advertised model from listGenerators. Refresh capabilities with testService if needed. '
 'Use multipart/form-data (image), or multipart/form-data / application/x-www-form-urlencoded (text only). '
 'Idol: image plus optional gaussians (32768–1048576, multiple of 32), seed, background, margin. '
 'For Idol or UniSHARP, send source_prompt instead of image to use the assigned external image service. Omit refine_prompt to refine when a Hub LLM is assigned; true requires one, false sends the original prompt. UniSHARP text input requires declared ERP output; projection is panorama. '
 'UniSHARP: image plus projection (perspective/panorama; panorama 2:1; noncommercial). '
 'GaussianArt free: prompt (nonblank, UTF-8 <=8192 bytes), optional quality and seed. '
 'GaussianArt circle: text, optional style, center_text, repeat, quality, seed; prompt only when advertised. '
 'Send only relevant fields; unknown and duplicate fields are rejected. Response 202 is acceptance, not completion. '
 'Poll getJob until completed/failed/cancelled. Do not blindly retry an ambiguous POST timeout.')


def install_api_docs(app, *, public_read):
    def openapi():
        if app.openapi_schema is not None:return app.openapi_schema
        schema=get_openapi(title=app.title,version=app.version,description='REST API v1. Existing wire contract; generation is asynchronous. See docs/API.md and examples/.',routes=app.routes)
        schema['tags']=[{'name':x} for x in ('System','Contents','Services','AI Services','Generation')]
        schema.setdefault('components',{}).setdefault('schemas',{}).update(SCHEMAS)
        for path,verb,oid,tag,summary,response,errors,public in OPS:
            operation=schema['paths'][path][verb]
            operation.update(operationId=oid,tags=[tag],summary=summary)
            if public and public_read:
                operation['security']=[{},*operation.get('security',[])]
            for p in operation.get('parameters',[]):
                if p['name']=='kind':p['schema'].update(enum=['scenes','objects'])
                if p['name']=='asset':p['schema'].update(enum=['content','camera','thumbnail'])
            responses=operation['responses'];success=next(k for k in responses if k.startswith('2'))
            if response:responses[success]['content']={'application/json':{'schema':ref(response)}}
            else:
                responses[success].update(content={t:{'schema':{'type':'string','format':'binary'}} for t in ('application/octet-stream','model/gltf-binary','application/json','image/png')},headers={'Content-Length':{'schema':I},'ETag':{'schema':S},'Content-Disposition':{'schema':S}})
            if oid=='playgroundImage':
                responses[success]={'description':'Validated test image, not persisted','content':{t:{'schema':{'type':'string','format':'binary'}} for t in ('image/png','image/jpeg','image/webp')},'headers':{'X-Elapsed-Ms':{'schema':I},'Cache-Control':{'schema':S}}}
            if oid=='downloadGeneratedInput':responses[success]['content']={'application/octet-stream':{'schema':{'type':'string','format':'binary'}}}
            for code in errors:responses[str(code)]={'description':ERRORS[code],'content':{'application/json':{'schema':ref('HubError')}}}
            if oid=='submitJob':
                operation['description']=JOB_DESCRIPTION
                # URL-encoded text is supported by the existing FastAPI form parser.
                # Do not advertise a binary image in the urlencoded variant.
                operation['requestBody']['content']['application/x-www-form-urlencoded']={'schema':obj({'name':S,'service_id':UUID,'model':S,'prompt':S,'quality':S,'seed':I,'style':S,'text':S,'center_text':S,'repeat':I,'source_prompt':S,'refine_prompt':B,'gaussians':I,'background':S,'margin':N,'projection':S},('name','service_id'))}
            if oid in ('testService','testAIService','cancelJob'):
                operation['description']='Send an empty JSON object ({}) with Content-Length, not a bodyless POST.'
                if oid=='testAIService':operation['description']+=' Default mode=models does not request inference; mode=inference makes one potentially billable request.'
                operation['requestBody']={'required':True,'content':{'application/json':{'schema':{'type':'object','additionalProperties':False},'example':{}}}}
        app.openapi_schema=schema
        return schema
    app.openapi=openapi
