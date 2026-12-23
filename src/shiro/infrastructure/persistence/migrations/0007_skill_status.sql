-- 0007 · habilidades aprendidas com outra IA esperam aprovação antes de valer (ADR-0028)

ALTER TABLE skill ADD COLUMN status TEXT NOT NULL DEFAULT 'ativa';
ALTER TABLE skill ADD COLUMN source TEXT NOT NULL DEFAULT 'shiro';
