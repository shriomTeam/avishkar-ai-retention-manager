"use client";
import { useMedicineGuard } from "@/components/medicine";
import { useEffect, useRef, useState } from "react";
import Link from "next/link";
import { useCan } from "@/components/me";
import { ApiError, post, useApi } from "@/lib/api";
import { PermissionLink } from "@/components/permission";
import { Crumb, Empty, ErrorState, Loading } from "@/components/ui";
import { useToast } from "@/components/toast";
import { locale, tr, useT } from "@/lib/i18n";

type Row = { patient_id: string; name: string; channel: string; direction: "in" | "out"; preview: string; at: string; state: string; state_label: string };
type Msg = { id: string; direction: "in" | "out"; channel: string; subject: string | null; text: string; at: string; status: string; error: string | null; sender: string };
type Pending = { id: string; kind: string; channel: string; context: string; draft: string; can_send: boolean };
type Thread = {
  patient: { id: string; name: string; phone: string | null; email: string | null; sms_opt_in: boolean; sms_opted_out: boolean; whatsapp_opted_out: boolean };
  reply_channel: "sms" | "whatsapp";  // WhatsApp only when the patient wrote there last, less than 24 hours ago
  auto_reply: boolean; auto_reply_available: boolean; waiting: number; messages: Msg[]; pending: Pending[];
};
type Filter = "all" | "needs_reply";

// One icon per channel, so you can see at once how a message came.
function ChannelIcon({ channel }: { channel: string }) {
  const { t } = useT();
  const [icon, label] = channel === "email" ? ["ti-mail", t("Email")] : channel === "whatsapp" ? ["ti-brand-whatsapp", "WhatsApp"] : ["ti-device-mobile", t("Text message")];
  return <i className={`ti ${icon} conv__chan`} title={label} aria-label={label} />;
}

function when(iso: string) {
  const d = new Date(iso), now = new Date();
  const hm = d.toLocaleTimeString(locale(), { hour: "2-digit", minute: "2-digit", hour12: false });
  const days = Math.floor((new Date(now.toDateString()).getTime() - new Date(d.toDateString()).getTime()) / 86400000);
  if (days <= 0) return hm;
  if (days === 1) return `${tr("Yesterday")} ${hm}`;
  return `${d.toLocaleDateString(locale(), { day: "numeric", month: "short" })} ${hm}`;
}

export default function ConversationsPage() {
  const { t, ts, mt } = useT();
  const [filter, setFilter] = useState<Filter>("all");
  const [sel, setSel] = useState<string | null>(null);
  const list = useApi<Row[]>(`/conversations?filter=${filter}`);
  const rows = list.data ?? [];
  const active = sel ?? rows[0]?.patient_id ?? null;
  const [mobileThread, setMobileThread] = useState(false);

  // New replies arrive while the page is open.
  const reloadList = list.reload;
  useEffect(() => { const t = setInterval(reloadList, 20000); return () => clearInterval(t); }, [reloadList]);

  return (
    <section className="page page--active">
      <Crumb items={[t("Workspace"), t("Conversations"), t("Messages")]} />
      <h1 className="h1">{t("Messages")}</h1>
      <div className="sub">{t("Every text between your clinic and your patients. Your team answers here.")}</div>

      <div className="chips">
        {([["all", t("All conversations")], ["needs_reply", t("Needs a reply")]] as [Filter, string][]).map(([k, l]) => (
          <button key={k} className={`chip${k === filter ? " chip--active" : ""}`} onClick={() => setFilter(k)}>{l}</button>
        ))}
      </div>

      {list.error ? <ErrorState message={list.error} onRetry={list.reload} /> : list.loading && !list.data ? <Loading rows={4} height={64} /> : rows.length === 0 ? (
        <Empty title={filter === "all" ? t("No conversations yet") : t("Nothing needs a reply")}
          text={filter === "all" ? t("Messages appear here after you send a text or a patient writes to your number.") : t("Every patient message has an answer.")} />
      ) : (
        <div className={`conv${mobileThread ? " conv--thread" : ""}`}>
          <div className="conv__list" role="list">
            {rows.map((r) => (
              <button key={r.patient_id} role="listitem" className={`conv__item${r.patient_id === active ? " conv__item--active" : ""}`}
                onClick={() => { setSel(r.patient_id); setMobileThread(true); }}>
                <span className="conv__top"><span className="conv__name">{r.name}</span><span className="conv__time">{when(r.at)}</span></span>
                <span className="conv__preview"><ChannelIcon channel={r.channel} /> {r.direction === "out" ? t("You: ") : ""}{mt(r.preview)}</span>
                <span className={`conv__state conv__state--${r.state}`}>{ts(r.state_label)}</span>
              </button>
            ))}
          </div>
          {active && <ThreadView key={active} id={active} onChanged={list.reload} onBack={() => setMobileThread(false)} />}
        </div>
      )}
    </section>
  );
}

function ThreadView({ id, onChanged, onBack }: { id: string; onChanged: () => void; onBack: () => void }) {
  const canSend = useCan()("messages.send");
  const { t, tn, ts, mt } = useT();
  const { data, error, reload } = useApi<Thread>(`/conversations/${id}`);
  const end = useRef<HTMLDivElement>(null);
  useEffect(() => { end.current?.scrollIntoView({ block: "end" }); }, [data?.messages.length]);
  const refresh = () => {
    reload(); onChanged();
    setTimeout(() => { reload(); onChanged(); }, 3000);  // the worker sends the text a moment after approval
  };
  useEffect(() => { const t = setInterval(reload, 20000); return () => clearInterval(t); }, [reload]);

  if (error) return <div className="conv__thread"><ErrorState message={error} onRetry={reload} /></div>;
  if (!data) return <div className="conv__thread"><Loading rows={3} height={56} /></div>;
  const { patient } = data;
  const newest = data.messages[data.messages.length - 1]?.channel ?? "sms";  // the newest message decides which address to show
  const viaEmail = newest === "email";
  const wroteOnWhatsApp = data.messages.filter((m) => m.direction === "in").at(-1)?.channel === "whatsapp";
  return (
    <div className="conv__thread">
      <div className="conv__head">
        <button className="table__btn table__btn--ghost conv__back" onClick={onBack}><i className="ti ti-arrow-left" /> {t("Back")}</button>
        <div>
          <div className="conv__title"><Link href={`/patients/${patient.id}`} className="name-link">{patient.name}</Link></div>
          <div className="conv__meta">
            <ChannelIcon channel={newest} />{" "}
            {viaEmail ? (patient.email ?? t("No email")) : (patient.phone ?? t("No phone"))}
            {!viaEmail && patient.sms_opted_out ? ` · ${t("Opted out of texts")}` : ""}{patient.whatsapp_opted_out ? ` · ${t("Opted out of WhatsApp")}` : ""}
            {" · "}<PermissionLink patientId={id} />
          </div>
        </div>
        {data.auto_reply && <span className="conv__auto conv__auto--on">{t("Auto-reply on")}</span>}
      </div>

      <div className="conv__msgs">
        {data.messages.map((m) => (
          <div key={m.id} className={`bubble bubble--${m.direction}`}>
            {m.subject && <div className="bubble__subject">{mt(m.subject)}</div>}
            <div className="bubble__text">{mt(m.text)}</div>
            <div className="bubble__meta">
              <ChannelIcon channel={m.channel} /> {ts(m.sender)} · {when(m.at)}{m.status === "failed" ? ` · ${t("Failed")}${m.error ? `: ${m.error}` : ""}` : ""}
              {m.status === "unconfirmed" && <div>{t("Not confirmed: the provider did not answer, so it may have arrived. We do not send it again.")}</div>}
            </div>
          </div>
        ))}
        {canSend && data.pending.map((d) => <Draft key={d.id} d={d} patientId={id} waiting={data.waiting} autoReply={data.auto_reply} agent={data.auto_reply_available} onDone={refresh} />)}
        <div ref={end} />
      </div>
      {!canSend ? (
        <div className="conv__hint" role="status">{t("Your role can read messages but not send them.")}</div>
      ) : data.auto_reply && !data.pending.some((d) => !d.can_send) ? (
        <div className="conv__hint conv__hint--auto" role="status">
          <i className="ti ti-sparkles" /> {t("Auto-reply is on. The AI agent answers this patient's texts by itself, so there is no message box.")}
          {" "}<Link href="/settings/connections">{t("Turn it off in Settings › Connections")}</Link> {t("to write your own texts and approve drafts.")}
        </div>
      ) : (
        <Composer patientId={id} name={patient.name} channel={data.reply_channel} late={wroteOnWhatsApp && data.reply_channel === "sms" && !patient.whatsapp_opted_out}
          blocked={data.reply_channel === "sms" && (patient.sms_opted_out || !patient.sms_opt_in || !patient.phone)}
          humanNeeded={data.auto_reply} onSent={refresh} />
      )}
    </div>
  );
}

function Draft({ d, patientId, waiting, autoReply, agent, onDone }: { d: Pending; patientId: string; waiting: number; autoReply: boolean; agent: boolean; onDone: () => void }) {
  const { t, tn, show } = useT();
  const [text, setText] = useState(d.draft);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const toast = useToast();
  const { guard, dialog } = useMedicineGuard();
  const run = async (fn: () => Promise<unknown>, ok: string) => {
    setBusy(true); setErr(null);
    try { await fn(); toast(ok); onDone(); } catch (x) { setErr(x instanceof ApiError || x instanceof Error ? x.message : t("Could not do that")); }
    setBusy(false);
  };

  if (!d.can_send) {
    return (
      <div className="draft draft--human" role="status">
        <div className="draft__title"><i className="ti ti-user-exclamation" /> {t("This message needs a person")}</div>
        <div className="draft__text">{show(d.draft || d.context)}</div>
        <div className="draft__help">
          {agent ? t("Answer the patient yourself (call or text). Then click Resolve so the agent can answer the next messages.")
            : t("Answer with a text below, or call the patient and then click Resolve.")}
          {agent && waiting > 0 && <> <strong>{tn(waiting, "{n} text is waiting.", "{n} texts are waiting.")}</strong> {t("The agent will write one reply to the newest text, using the whole thread.")}</>}
        </div>
        {err && <div className="form-error" role="alert">{err}</div>}
        <div className="draft__actions">
          <button className="table__btn" disabled={busy}
            onClick={() => run(() => post(`/conversations/${patientId}/resolve`), !agent ? t("Resolved") : waiting > 0 ? t("Resolved. The agent is writing a reply to the newest text.") : t("Resolved. The agent will answer the next message."))}>
            {t("Resolve")}</button>
          <Link href="/" className="table__btn table__btn--ghost" style={{ textDecoration: "none", display: "inline-block" }}>{t("Open Today")}</Link>
        </div>
      </div>
    );
  }
  return (
    <div className="draft">
      <div className="draft__title"><i className="ti ti-sparkles" /> {t("AI draft reply · waiting for your approval")}</div>
      <textarea className="note__edit" value={text} maxLength={1000} onChange={(e) => setText(e.target.value)} aria-label={t("Draft reply")} />
      {err && <div className="form-error" role="alert">{err}</div>}
      {dialog}
      <div className="draft__actions">
        <button className="table__btn" disabled={busy || !text.trim()}
          onClick={() => run(() => guard((confirm_medicine) => post(`/actions/${d.id}/approve`, { ...(text !== d.draft ? { body: text } : {}), confirm_medicine })), t("Reply approved. It goes out now."))}>{t("Approve & send")}</button>
        <button className="table__btn table__btn--ghost" disabled={busy}
          onClick={() => run(() => post(`/actions/${d.id}/skip`), t("Draft skipped."))}>{t("Skip")}</button>
      </div>
      {!autoReply && <div className="draft__help">{t("Texts go out only between 9:00 and 21:00 in the clinic time zone, and never to a patient who opted out.")}</div>}
    </div>
  );
}

function Composer({ patientId, name, channel, late, blocked, humanNeeded, onSent }: { patientId: string; name: string; channel: "sms" | "whatsapp"; late: boolean; blocked: boolean; humanNeeded: boolean; onSent: () => void }) {
  const { t } = useT();
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const toast = useToast();
  const wa = channel === "whatsapp";
  const { guard, dialog } = useMedicineGuard();
  const send = async () => {
    if (busy || !text.trim()) return;
    setBusy(true); setErr(null);
    try { let sure = true; await guard(async (confirm_medicine) => { sure = (await post<{ status: string }>(`/conversations/${patientId}/send`, { text: text.trim(), channel, confirm_medicine })).status !== "unconfirmed"; }); setText(""); toast(!sure ? t("Not confirmed: it may have arrived. We do not send it again.") : wa ? t("WhatsApp message sent.") : t("Text sent.")); onSent(); }
    catch (x) { setErr(x instanceof ApiError || x instanceof Error ? x.message : wa ? t("Could not send the message") : t("Could not send the text")); }
    setBusy(false);
  };
  return (
    <form className="composer" onSubmit={(e) => { e.preventDefault(); send(); }}>
      {late && <div className="draft__help">{t("{name} wrote on WhatsApp more than 24 hours ago. WhatsApp allows free answers for 24 hours only, so this goes out as a text.", { name })}</div>}
      {blocked && <div className="form-error" role="status">{t("{name} cannot get texts (no consent or no phone number).", { name })}</div>}
      <div className="composer__row">
        <textarea className="note__edit composer__input" rows={2} value={text} maxLength={1000} disabled={blocked || busy}
          placeholder={humanNeeded ? t("Write to {name}. The AI agent handed this chat to you.", { name }) : wa ? t("Answer {name} on WhatsApp…", { name }) : t("Write a text to {name}…", { name })}
          aria-label={t("Message to the patient")} onChange={(e) => setText(e.target.value)}
          onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); send(); } }} />
        <button type="submit" className="table__btn" disabled={blocked || busy || !text.trim()}>{busy ? t("Sending…") : t("Send")}</button>
      </div>
      {err && <div className="form-error" role="alert">{err}</div>}
      <div className="draft__help">{wa ? t("Goes out now on WhatsApp, because the patient wrote there. Sending your own message closes any open reply card for this patient. Messages go out only between 9:00 and 21:00 clinic time.") : t("Goes out now as a text. Sending your own text closes any open reply card for this patient. Texts go out only between 9:00 and 21:00 clinic time.")}</div>
      {dialog}
    </form>
  );
}
