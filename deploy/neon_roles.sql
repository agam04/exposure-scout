-- Superseded by scripts/setup_neon.py (generates passwords, writes .env). Kept for reference.
-- Run ONCE as the Neon project owner (e.g. in the Neon SQL editor), after replacing the two passwords.
-- G4: the agent connects as scout_agent_ro (SELECT only). persist + approvals use scout_writer.
CREATE ROLE scout_writer LOGIN PASSWORD 'REPLACE_WRITER_PASSWORD';
CREATE ROLE scout_agent_ro LOGIN PASSWORD 'REPLACE_RO_PASSWORD';

GRANT USAGE, CREATE ON SCHEMA public TO scout_writer;
GRANT USAGE ON SCHEMA public TO scout_agent_ro;

-- Tables created later by scout_writer (via migrations) are readable by the agent role.
ALTER DEFAULT PRIVILEGES FOR ROLE scout_writer IN SCHEMA public GRANT SELECT ON TABLES TO scout_agent_ro;
