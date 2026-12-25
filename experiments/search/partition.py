from bench_tree import *
import resource,sys,statistics,contextlib
def directory(i):
    return f"src/h{i//2}/p{i}"
def run(exe,root,n,width,cycles,out):
    project=root/'project'
    home=root/'home'
    private=root/'private'
    project.mkdir()
    home.mkdir()
    stride=n//256
    def name(pkg):
        return directory(pkg//stride)
    fixture=build(project,n,width)
    expected=sorted((q, name(int(p[3:6]))+'/'+p,l,b) for q,p,l,b in fixture)
    groups=[['src'],['src/h0','src/h1'],[directory(i) for i in range(4)]]
    for i in range(4):
        (project/directory(i)).mkdir(parents=True)
    for pkg in range(n//64):
        src=project/f'pkg{pkg:03}'
        src.rename(project/name(pkg)/src.name)
    hash0=fingerprint(project)
    env=clean_env(home)
    revisions={}
    rng=random.Random(94376)
    timings={x:[] for x in [1,2,4]}
    record(out,dict(files=n,width=width,cycles=cycles,groups=groups,expected=expected,env=environment(),
        hash=hash0,exe=digest(exe),script=digest(Path(__file__))))
    for turn in range(cycles+1):
        for group in rng.sample(groups,len(groups)):
            k=len(group)
            commands=[[exe,'--json','--no-history','--state',private,'search','--context',ctx,*QUERIES] for ctx in group]
            stats=resource.getrusage(resource.RUSAGE_CHILDREN)
            with contextlib.ExitStack() as es:
                start=clock()
                procs=[es.enter_context(subprocess.Popen(command,cwd=project,env=env,stdin=subprocess.DEVNULL,
                           stdout=subprocess.PIPE,stderr=subprocess.PIPE)) for command in commands]
                data=[p.communicate(timeout=18) for p in procs]
                elapsed=clock()-start
            end=resource.getrusage(resource.RUSAGE_CHILDREN)
            cpu=int((end.ru_utime+end.ru_stime-stats.ru_utime-stats.ru_stime)*1e9)
            rows=[]
            for path,p,(raw,err) in zip(group,procs,data,strict=True):
                assert p.returncode==0 and not err, (p.returncode,err[:100],raw[:440])
                event=json.loads(raw)
                assert event['event']=='terminal' and event['status']=='answered'
                res=event['result']
                assert res['files']==n//k and res['bytes']==n//k*width and res['omitted']==0, res
                assert revisions.setdefault(path,res['revision'])==res['revision']
                assert [r['query'] for r in res['results']]==list(QUERIES)
                for entry in res['results']:
                    assert not entry['truncated'] and entry['matches']==len(entry['hits'])
                    for h in entry['hits']:
                        assert h['excerpt'].startswith(entry['query'])
                        rows.append((entry['query'], h['path'], h['line'], h['byte']))
            assert sorted(rows)==expected
            record(out,dict(trial=turn,count=k,wall=elapsed,cpu=cpu,nvcsw=end.ru_nvcsw-stats.ru_nvcsw,
                         nivcsw=end.ru_nivcsw-stats.ru_nivcsw,faults=end.ru_minflt-stats.ru_minflt))
            if turn>0:timings[k].append((elapsed,cpu))
        if turn%10==0:print(turn,flush=True)
    assert fingerprint(project)==hash0 and not private.exists()
    record(out,dict(revisions=revisions,after=environment(),complete=True))
    for n,rows in timings.items():
        print(n, [round(statistics.median(v)/1e6,2) for v in zip(*rows,strict=True)],
              sum(x[0]<y[0] for x,y in zip(rows,timings[1])))
with tempfile.TemporaryDirectory() as root,Path(sys.argv[5]).open('x') as out:
    run(Path(sys.argv[1]).resolve(),Path(root),*map(int,sys.argv[2:5]),out)
