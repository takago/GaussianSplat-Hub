"""Label-scoped Docker uninstall; intentionally does not interpolate Compose secrets."""
import json


def uninstall_project(d, name):
    if name == 'server':
        path = d.STATE/'server-project'
        if path.is_symlink():
            raise d.DeployError('Invalid server project state')
        if not path.exists():
            return 'gaussiansplat-server'
    return d.project_for(name)


def docker_lines(d, *args):
    return [line for line in d.docker(*args,capture=True).decode().splitlines() if line.strip()]


def uninstall_plan(d, names, purge):
    plan = {'containers': [], 'images': [], 'networks': [], 'volumes': []}
    # Capture image IDs before removing containers. Delete only our standard
    # image tags or dangling images with matching project/service provenance.
    rows = [json.loads(x) for x in d.docker_lines('image','ls','--no-trunc','--format','{{json .}}')]
    images = {}
    for row in rows:
        images.setdefault(row['ID'], []).append((row['Repository'],row['Tag']))
    for name in names:
        project = d.uninstall_project(name)
        filters = ('--filter',f'label=com.docker.compose.project={project}',
                   '--filter',f'label=com.docker.compose.service={name}')
        ids = d.docker_lines('ps','-aq','--no-trunc',*filters)
        attached = set()
        for cid in ids:
            labels=json.loads(d.docker('container','inspect','--format','{{json .Config.Labels}}',cid,capture=True)) or {}
            if labels.get('com.docker.compose.project')!=project or labels.get('com.docker.compose.service')!=name:continue
            plan['containers'].append(cid)
            attached.update(d.docker_lines('container','inspect','--format','{{.Image}}',cid))
        labelled = set(d.docker_lines('image','ls','--no-trunc','--filter',f'label=com.docker.compose.project={project}',
                         '--filter',f'label=com.docker.compose.service={name}','--format','{{.ID}}'))
        expected = {d.ART_IMAGE} if name=='gaussianart' else {f'{project}-{name}:latest'}
        for image_id,tags in images.items():
            if all(pair==('<none>','<none>') for pair in tags):
                if image_id in attached:
                    plan['images'].append((image_id,image_id))
                elif image_id in labelled:
                    labels=json.loads(d.docker('image','inspect','--format','{{json .Config.Labels}}',image_id,capture=True)) or {}
                    if labels.get('com.docker.compose.project')==project and labels.get('com.docker.compose.service')==name:
                        plan['images'].append((image_id,image_id))
            else:
                for repo,tag in tags:
                    ref=f'{repo}:{tag}'
                    if ref in expected:
                        plan['images'].append((ref,image_id))
        networks = d.docker_lines('network','ls','--filter',f'label=com.docker.compose.project={project}',
                                '--filter','label=com.docker.compose.network=default','--format','{{.Name}}')
        if project+'_default' in networks:
            labels=json.loads(d.docker('network','inspect','--format','{{json .Labels}}',project+'_default',capture=True)) or {}
            if labels.get('com.docker.compose.project')==project and labels.get('com.docker.compose.network')=='default':
                plan['networks'].append(project+'_default')
        if purge:
            for key in d.VOLUME_KEYS[name]:
                candidates = d.docker_lines('volume','ls','--filter',f'label=com.docker.compose.project={project}',
                              '--filter',f'label=com.docker.compose.volume={key}','--format','{{.Name}}')
                if project+'_'+key in candidates:
                    labels=json.loads(d.docker('volume','inspect','--format','{{json .Labels}}',project+'_'+key,capture=True)) or {}
                    if labels.get('com.docker.compose.project')==project and labels.get('com.docker.compose.volume')==key:
                        plan['volumes'].append(project+'_'+key)
    if set(names)==set(d.NAMES):
        local = d.docker_lines('network','ls','--filter','label=org.gaussiansplat.hub=local','--format','{{.Name}}')
        if d.NETWORK in local:
            labels=json.loads(d.docker('network','inspect','--format','{{json .Labels}}',d.NETWORK,capture=True)) or {}
            if labels.get('org.gaussiansplat.hub')=='local':plan['networks'].append(d.NETWORK)
    return {key:list(dict.fromkeys(values)) for key,values in plan.items()}


def uninstall(d, names, *, purge=False, dry_run=False, ack=False):
    plan = d.uninstall_plan(names,purge)
    for kind,values in plan.items():
        print(f'{kind}: '+(', '.join(x[0] if kind=='images' else x for x in values) or '(none)'))
    print('Preserved: host .env / .hub settings, backups, upstream checkout and bind-mounted checkpoints.')
    print('Catalogue registrations are not changed; removed generators appear offline until reinstalled or removed in WebUI.')
    if not purge:print('Named data/model volumes are preserved.')
    else:print('WARNING: listed volumes contain irreplaceable catalogue data/signing keys or model caches; deletion is permanent.')
    if dry_run or not any(plan.values()):return
    d.confirm(ack,'Uninstall listed Docker resources? Active jobs may be interrupted. Continue?')
    # No force, no global prune, no -v on container removal. Docker refuses
    # resources still in use. Re-check images/networks after container removal.
    for cid in plan['containers']:
        d.docker('stop',cid)
        d.docker('rm',cid)
    for ref,image_id in plan['images']:
        if d.docker_lines('ps','-aq','--filter',f'ancestor={image_id}'):
            print(f'Keeping image {ref}: referenced by another container.');continue
        # Avoid deleting a tag that was changed since planning.
        current=[json.loads(row) for row in d.docker_lines('image','ls','--no-trunc','--format','{{json .}}')]
        matching=[row for row in current if row['ID']==image_id]
        if ref==image_id:
            if not matching or any((r['Repository'],r['Tag'])!=('<none>','<none>') for r in matching):
                print(f'Keeping image {ref}: no longer dangling or absent.');continue
        elif not any(f"{r['Repository']}:{r['Tag']}"==ref for r in matching):
            print(f'Keeping image {ref}: tag changed or absent.');continue
        d.docker('image','rm',ref)
    for name in plan['networks']:
        if d.docker_lines('network','inspect','--format','{{range .Containers}}{{println .Name}}{{end}}',name):
            print(f'Keeping network {name}: connected containers remain.');continue
        d.docker('network','rm',name)
    for name in plan['volumes']:
        if d.docker_lines('ps','-aq','--filter',f'volume={name}'):
            print(f'Keeping volume {name}: referenced by another container.');continue
        d.docker('volume','rm',name)
    print('Uninstall finished. Re-run with --dry-run to inspect remaining matching resources.')
