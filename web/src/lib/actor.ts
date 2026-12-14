import { hasKey, t } from "../i18n/t";

const AGENT = "agent:";
const HUMAN = "human:";
const WORKER = "worker:";
const TABLET = "tablet:";

// Who acted, in words: agent:<name> by the words of its role (actor.agent.<name>), else as "agent <name>";
// human:<login> by the login; worker:<personnel_no> as "рабочий <name>"; tablet:<id> as "планшет участка";
// any other actor as it came.
export function actorText(actor: string): string {
  if (actor.startsWith(AGENT) && actor.length > AGENT.length) {
    const name = actor.slice(AGENT.length);
    const key = `actor.agent.${name}`;
    return hasKey(key) ? t(key) : t("actor.agent", { name });
  }
  if (actor.startsWith(HUMAN) && actor.length > HUMAN.length) return actor.slice(HUMAN.length);
  if (actor.startsWith(WORKER) && actor.length > WORKER.length) {
    const name = actor.slice(WORKER.length);
    return t("actor.worker", { name });
  }
  if (actor.startsWith(TABLET)) return t("actor.tablet");
  return actor;
}
