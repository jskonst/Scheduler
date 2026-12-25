ALTER TABLE bot_outbox DROP CONSTRAINT bot_outbox_kind_check;
ALTER TABLE bot_outbox ADD CONSTRAINT bot_outbox_kind_check CHECK
    (kind IN ('support_request','support_resolution','admin_alert','lesson_reminder','teacher_change','daily_schedule','service_update','service_updates_prompt','account_access'));

CREATE FUNCTION scheduler_account_events() RETURNS TRIGGER
LANGUAGE plpgsql SECURITY DEFINER SET search_path FROM CURRENT AS $$
DECLARE
    message TEXT;
    recipient TEXT;
BEGIN
    IF TG_OP='DELETE' THEN
        IF OLD.max_id IS NOT NULL THEN
            DELETE FROM max_profiles WHERE user_id=OLD.max_id;
            DELETE FROM max_inbox WHERE user_id=OLD.max_id;
        END IF;
        RETURN OLD;
    END IF;
    IF NEW.owner_id IS DISTINCT FROM OLD.owner_id THEN
        message := 'Изменилась привязка Telegram к аккаунту Scheduler. Если вы не меняли её, обратитесь в поддержку.';
    ELSIF NEW.recovery_hash IS DISTINCT FROM OLD.recovery_hash AND NEW.recovery_hash IS NOT NULL THEN
        message := 'Выпущен новый резервный код Scheduler. Старый код больше не действует. Если вы не запрашивали код, обратитесь в поддержку.';
    ELSIF NEW.max_id IS DISTINCT FROM OLD.max_id AND NEW.owner_id NOT LIKE 'max:%' THEN
        message := CASE WHEN NEW.max_id IS NULL THEN 'MAX отключён от вашего аккаунта Scheduler.' ELSE 'К вашему аккаунту Scheduler подключён MAX.' END;
    ELSE
        RETURN NEW;
    END IF;
    FOR recipient IN SELECT DISTINCT id FROM users
        WHERE id IN (OLD.owner_id,NEW.owner_id) AND id ~ '^[1-9][0-9]*$' AND NOT bot_blocked
    LOOP
        INSERT INTO bot_outbox(id,user_id,kind,body) VALUES(gen_random_uuid()::text,recipient,'account_access',message);
    END LOOP;
    IF NEW.max_id IS NOT NULL AND EXISTS (SELECT 1 FROM messenger_settings WHERE channel='max' AND enabled) THEN
        INSERT INTO max_inbox(id,user_id,payload,response)
        VALUES('account:'||gen_random_uuid()::text,NEW.max_id,'',message);
    END IF;
    RETURN NEW;
END $$;
REVOKE ALL ON FUNCTION scheduler_account_events() FROM PUBLIC;
DO $$
BEGIN
    EXECUTE format('ALTER FUNCTION scheduler_account_events() SET search_path TO pg_catalog, %I, pg_temp',current_schema());
END $$;
CREATE TRIGGER scheduler_account_events AFTER DELETE OR UPDATE OF owner_id,max_id,recovery_hash ON scheduler_accounts
    FOR EACH ROW EXECUTE FUNCTION scheduler_account_events();
