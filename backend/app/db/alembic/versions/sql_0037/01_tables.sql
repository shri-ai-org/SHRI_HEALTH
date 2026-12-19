-- Generated from the models (app/db/models/admin/practice.py TodoNote) for migration 0037
-- (D128, #508). Frozen: schema changes are new revisions.

CREATE TABLE admin.todo_note (
	user_id UUID NOT NULL, 
	text VARCHAR(500) NOT NULL, 
	due_date DATE, 
	done BOOLEAN DEFAULT false NOT NULL, 
	done_at TIMESTAMP WITH TIME ZONE, 
	id UUID NOT NULL, 
	tenant_id UUID NOT NULL, 
	created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
	updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
	version INTEGER DEFAULT 1 NOT NULL, 
	CONSTRAINT pk_todo_note PRIMARY KEY (id), 
	CONSTRAINT ck_todo_note_text_given CHECK (length(trim(text)) >= 1), 
	CONSTRAINT ck_todo_note_done_has_time CHECK (done = (done_at IS NOT NULL)), 
	CONSTRAINT fk_todo_note_user_id_app_user FOREIGN KEY(user_id) REFERENCES admin.app_user (id), 
	CONSTRAINT fk_todo_note_tenant_id_tenant FOREIGN KEY(tenant_id) REFERENCES admin.tenant (id) ON DELETE RESTRICT
);

CREATE INDEX ix_todo_note_tenant_id ON admin.todo_note (tenant_id);

CREATE INDEX ix_todo_note_user_id_done_due_date ON admin.todo_note (user_id, done, due_date);
