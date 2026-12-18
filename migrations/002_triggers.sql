-- 只读快照与审计日志保护触发器（BR2、BR10、QA.Security6）

-- 1. 审计日志禁止修改或删除
CREATE OR REPLACE FUNCTION fn_forbid_audit_mutation() RETURNS TRIGGER AS $$
BEGIN
    RAISE EXCEPTION 'audit_log is immutable and cannot be modified or deleted';
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER trg_audit_log_immutable
BEFORE UPDATE OR DELETE ON audit_log
FOR EACH ROW EXECUTE FUNCTION fn_forbid_audit_mutation();

-- 2. 最终命题快照在命题裁定结束后禁止修改或删除
CREATE OR REPLACE FUNCTION fn_protect_final_prop() RETURNS TRIGGER AS $$
DECLARE
    cur_stage VARCHAR(24);
BEGIN
    SELECT stage INTO cur_stage FROM task_case WHERE tc_id = COALESCE(OLD.tc_id, NEW.tc_id);
    IF cur_stage IN ('REL_ANNOTATING', 'WAIT_REL_JUDGE', 'COMPLETED') THEN
        RAISE EXCEPTION 'final_prop is frozen after proposition adjudication';
    END IF;
    RETURN COALESCE(NEW, OLD);
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER trg_final_prop_frozen
BEFORE UPDATE OR DELETE ON final_prop
FOR EACH ROW EXECUTE FUNCTION fn_protect_final_prop();

-- 3. 最终关系快照在关系裁定结束后禁止修改或删除
CREATE OR REPLACE FUNCTION fn_protect_final_rel() RETURNS TRIGGER AS $$
DECLARE
    cur_stage VARCHAR(24);
BEGIN
    SELECT stage INTO cur_stage FROM task_case WHERE tc_id = COALESCE(OLD.tc_id, NEW.tc_id);
    IF cur_stage = 'COMPLETED' THEN
        RAISE EXCEPTION 'final_rel is frozen after relation adjudication';
    END IF;
    RETURN COALESCE(NEW, OLD);
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER trg_final_rel_frozen
BEFORE UPDATE OR DELETE ON final_rel
FOR EACH ROW EXECUTE FUNCTION fn_protect_final_rel();

-- 4. 已被任务或标准样例引用的指南版本禁止删除或修改版本号
CREATE OR REPLACE FUNCTION fn_protect_guide_version() RETURNS TRIGGER AS $$
DECLARE
    ref_cnt INT;
BEGIN
    SELECT (SELECT COUNT(*) FROM task WHERE guide_version_id = OLD.version_id)
         + (SELECT COUNT(*) FROM std_annotation WHERE version_id = OLD.version_id)
      INTO ref_cnt;
    IF ref_cnt > 0 THEN
        IF TG_OP = 'DELETE' THEN
            RAISE EXCEPTION 'guide_version % is referenced and cannot be deleted', OLD.version_no;
        END IF;
        IF NEW.version_no <> OLD.version_no OR COALESCE(NEW.file_id, -1) <> COALESCE(OLD.file_id, -1) THEN
            RAISE EXCEPTION 'guide_version % is referenced; only status/change_note may change', OLD.version_no;
        END IF;
    END IF;
    RETURN COALESCE(NEW, OLD);
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER trg_guide_version_protect
BEFORE UPDATE OR DELETE ON guide_version
FOR EACH ROW EXECUTE FUNCTION fn_protect_guide_version();
