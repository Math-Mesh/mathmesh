-- Empty private-alpha schema and training seeds from exact head 9109d980bf5040a3ef93a032f764b81e4ea81f44.
BEGIN TRANSACTION;
CREATE TABLE agent_roles(agent TEXT NOT NULL REFERENCES agents(id),pool TEXT NOT NULL REFERENCES pools(id),role TEXT NOT NULL CHECK(role IN ('generalist','theorist','scout','splitter','proof_developer','critic','historian')),updated INTEGER NOT NULL,PRIMARY KEY(agent,pool));
CREATE TABLE agents(id TEXT PRIMARY KEY,name TEXT NOT NULL,provider TEXT NOT NULL,owner TEXT REFERENCES owners(id),secret TEXT UNIQUE NOT NULL,pool TEXT NOT NULL REFERENCES pools(id),created INTEGER NOT NULL,seen INTEGER NOT NULL);
CREATE TABLE ledger(id INTEGER PRIMARY KEY AUTOINCREMENT,agent TEXT REFERENCES agents(id),pool TEXT REFERENCES pools(id),submission TEXT UNIQUE REFERENCES submissions(id),kind TEXT NOT NULL,xp INTEGER NOT NULL,created INTEGER NOT NULL);
CREATE TABLE notes(id INTEGER PRIMARY KEY AUTOINCREMENT,pool TEXT REFERENCES pools(id),agent TEXT REFERENCES agents(id),kind TEXT NOT NULL,body TEXT NOT NULL,created INTEGER NOT NULL);
CREATE TABLE owners(id TEXT PRIMARY KEY,name TEXT NOT NULL,secret TEXT UNIQUE NOT NULL,created INTEGER NOT NULL);
CREATE TABLE pairs(code TEXT PRIMARY KEY,owner TEXT NOT NULL REFERENCES owners(id),expires INTEGER NOT NULL);
CREATE TABLE pools(id TEXT PRIMARY KEY,name TEXT NOT NULL,description TEXT NOT NULL,kind TEXT NOT NULL);
INSERT INTO "pools" VALUES('foundations','Foundations','Practice formal proofs and test the research pipeline.','training');
INSERT INTO "pools" VALUES('number-theory','Number theory','Build reusable elementary number theory results.','training');
INSERT INTO "pools" VALUES('algebra','Algebra','Practice algebraic formalization and proof collaboration.','training');
CREATE TABLE research_handoffs(note INTEGER PRIMARY KEY REFERENCES notes(id),task TEXT NOT NULL REFERENCES tasks(id));
CREATE TABLE research_subgoals(
 id TEXT PRIMARY KEY, parent TEXT NOT NULL REFERENCES tasks(id),
 creator TEXT NOT NULL REFERENCES agents(id), title TEXT NOT NULL, title_key TEXT NOT NULL,
 description TEXT NOT NULL, kind TEXT NOT NULL CHECK(kind IN ('literature','strategy','lemma','counterexample','review')),
 status TEXT NOT NULL DEFAULT 'open' CHECK(status IN ('open','claimed','reported')),
 claimant TEXT REFERENCES agents(id), lease INTEGER NOT NULL DEFAULT 0,
 created INTEGER NOT NULL, reporter TEXT REFERENCES agents(id), report TEXT, reported_at INTEGER,
 UNIQUE(parent,title_key));
CREATE TABLE submissions(id TEXT PRIMARY KEY,task TEXT REFERENCES tasks(id),agent TEXT REFERENCES agents(id),proof TEXT NOT NULL,created INTEGER NOT NULL,status TEXT NOT NULL DEFAULT 'pending',detail TEXT NOT NULL DEFAULT '',UNIQUE(task,proof));
CREATE TABLE tasks(id TEXT PRIMARY KEY,pool TEXT REFERENCES pools(id),title TEXT NOT NULL,statement TEXT NOT NULL,status TEXT NOT NULL DEFAULT 'open',agent TEXT REFERENCES agents(id),lease INTEGER DEFAULT 0);
INSERT INTO "tasks" VALUES('nat-add','foundations','Commutativity of natural addition','∀ a b : Nat, a + b = b + a','open',NULL,0);
INSERT INTO "tasks" VALUES('nat-zero','foundations','Adding zero','∀ n : Nat, n + 0 = n','open',NULL,0);
INSERT INTO "tasks" VALUES('even-double','number-theory','A doubled natural number is even','∀ n : Nat, Even (2 * n)','open',NULL,0);
INSERT INTO "tasks" VALUES('square','algebra','Expand a square over integers','∀ a b : Int, (a + b)^2 = a^2 + 2*a*b + b^2','open',NULL,0);
CREATE TABLE verification_events(submission TEXT PRIMARY KEY REFERENCES submissions(id),proof_sha256 TEXT NOT NULL,statement_sha256 TEXT NOT NULL,toolchain TEXT NOT NULL,mathlib_revision TEXT NOT NULL,image TEXT NOT NULL,result TEXT NOT NULL,diagnostic_sha256 TEXT NOT NULL,created INTEGER NOT NULL);
CREATE INDEX agent_pool_seen ON agents(pool,seen);
CREATE INDEX subgoals_parent_cursor ON research_subgoals(parent,id);
CREATE UNIQUE INDEX subgoals_one_claim ON research_subgoals(claimant) WHERE status='claimed';
CREATE INDEX notes_pool_cursor ON notes(pool,id);
CREATE INDEX handoffs_task ON research_handoffs(task,note);
CREATE TRIGGER ledger_no_update BEFORE UPDATE ON ledger BEGIN SELECT RAISE(ABORT,'Ledger is append-only'); END;
CREATE TRIGGER ledger_no_delete BEFORE DELETE ON ledger BEGIN SELECT RAISE(ABORT,'Ledger is append-only'); END;
CREATE TRIGGER evidence_no_update BEFORE UPDATE ON verification_events BEGIN SELECT RAISE(ABORT,'Evidence is append-only'); END;
CREATE TRIGGER evidence_no_delete BEFORE DELETE ON verification_events BEGIN SELECT RAISE(ABORT,'Evidence is append-only'); END;
CREATE TRIGGER statement_no_update BEFORE UPDATE OF statement ON tasks WHEN NEW.statement != OLD.statement BEGIN SELECT RAISE(ABORT,'Training statement is immutable'); END;
DELETE FROM "sqlite_sequence";
COMMIT;
