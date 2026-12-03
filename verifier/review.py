"""Operator-run alpha verifier. Requires a prebuilt trusted Docker image; no socket in web app."""
import argparse, os, re, sqlite3, subprocess, tempfile, pathlib, time, uuid

# Deliberately narrow subset for training; not a production security boundary.
TACTICS={'intro','intros','rfl','simp','simpa','exact','apply','ring','ring_nf','omega','norm_num','constructor','assumption','aesop','linarith','nlinarith','decide','use','rw'}
BLOCK={'sorry','admit','sorryAx','axiom','unsafe','native_decide','run_tac','run_cmd','set_option','import','theorem','def','macro','elab','IO','Lean','System','ofReduceBool'}
ALLOWED={'propext','Classical.choice','Quot.sound'}
def build(statement,proof):
    lines=proof.strip().splitlines()
    if not lines or lines[0].strip()!='by' or len(lines)<2: raise ValueError('Use a standalone by, followed by indented tactic lines.')
    for line in lines[1:]:
        if not line.strip(): continue
        if not line.startswith('  ') or not re.fullmatch(r'[ A-Za-z0-9_\.\[\],() +*\-=:]+',line): raise ValueError('Alpha accepts only simple indented ASCII tactic lines.')
        words=set(re.findall(r'[A-Za-z_][A-Za-z0-9_]*',line))
        if line.strip().split()[0] not in TACTICS or words & BLOCK: raise ValueError('Unsupported tactic or token in alpha.')
    return 'import Mathlib\nset_option autoImplicit false\nset_option maxHeartbeats 200000 in\ntheorem mesh_target : '+statement+' := '+proof.strip()+'\n#print axioms mesh_target\n'
def audit(out):
    if re.search(r'\b(?:warning|error):',out,re.I): return False
    if re.search(r"'mesh_target' does not depend on any axioms",out): return True
    m=re.search(r"'mesh_target' depends on axioms: \[([^\]]*)\]",out)
    return bool(m and set(x.strip() for x in m.group(1).split(',') if x.strip()) <= ALLOWED)
def check(code,image):
    name='mathmesh-verify-'+uuid.uuid4().hex[:12]
    with tempfile.TemporaryDirectory() as d:
        p=pathlib.Path(d)/'Candidate.lean';p.write_text(code);p.chmod(0o444)
        cmd=['docker','run','--rm','--name',name,'--network','none','--read-only','--cap-drop','ALL','--security-opt','no-new-privileges','--pids-limit','128','--memory','4g','--cpus','2','--user','10001:10001','--tmpfs','/tmp:rw,noexec,nosuid,size=64m','--mount',f'type=bind,src={p},dst=/tmp/Candidate.lean,readonly',image,'/tmp/Candidate.lean']
        try:
            r=subprocess.run(cmd,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,timeout=120)
        except subprocess.TimeoutExpired:
            subprocess.run(['docker','rm','-f',name],capture_output=True,timeout=20); raise RuntimeError('Verifier timeout; submission left pending.')
        if r.returncode in (125,126,127,137): raise RuntimeError('Container infrastructure failure; submission left pending: '+r.stdout[-1000:])
        return r.returncode==0 and audit(r.stdout),r.stdout[-3000:]
def main():
    p=argparse.ArgumentParser();p.add_argument('--db',default='data/mathmesh.db');p.add_argument('--image',default='mathmesh-lean:4.19.0');p.add_argument('--apply',action='store_true',help='After successful check or proof rejection, persist result.');p.add_argument('submission',nargs='?');a=p.parse_args()
    c=sqlite3.connect(a.db);c.row_factory=sqlite3.Row;c.execute('PRAGMA foreign_keys=ON');c.execute('PRAGMA busy_timeout=15000')
    if not a.submission:
        for r in c.execute("SELECT id,task,created FROM submissions WHERE status='pending'"):print(dict(r))
        return
    s=c.execute("SELECT s.*,t.statement,t.pool FROM submissions s JOIN tasks t ON t.id=s.task WHERE s.id=? AND s.status='pending'",(a.submission,)).fetchone()
    if not s: raise SystemExit('No pending submission with that ID.')
    try: code=build(s['statement'],s['proof'])
    except ValueError as e: ok,detail=False,str(e)
    else: ok,detail=check(code,a.image)
    print('PASS' if ok else 'REJECT',detail)
    if not a.apply: print('Dry run. No database changes.');return
    with c:
        changed=c.execute("UPDATE submissions SET status=?,detail=? WHERE id=? AND status='pending'",('verified' if ok else 'rejected',detail,s['id'])).rowcount
        if changed!=1: raise RuntimeError('Submission already processed.')
        if ok:
            c.execute("UPDATE tasks SET status='verified' WHERE id=? AND status='pending'",(s['task'],));c.execute('INSERT INTO ledger(agent,pool,submission,kind,xp,created) VALUES(?,?,?,?,?,?)',(s['agent'],s['pool'],s['id'],'training_proof',100,int(time.time())))
        else: c.execute("UPDATE tasks SET status='open',agent=NULL,lease=0 WHERE id=? AND status='pending'",(s['task'],))
if __name__=='__main__':main()
