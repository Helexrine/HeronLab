import React, { useId, useState } from "react";
import { knowledgeApi, type KnowledgeCard, type KnowledgeGraph } from "./api";
import { ConfirmModal } from "../../components/ConfirmModal";
import { CustomSelect } from "../../components/CustomSelect";
import { ModalDialog } from "../../components/ModalDialog";
import { RenameModal } from "../../components/RenameModal";
import { useI18n } from "../../i18n";
import { findByName, searchCards } from "./cardNames";
import { isAbove, listedBy } from "./cardItems";
import { deleteCardWithUndo } from "./knowledgeUndo";

/** That one card is listed below another, or linked symmetrically as related. */
export interface CardLink {
  lower: KnowledgeCard;
  upper: KnowledgeCard;
  branches: KnowledgeCard["branches"];
  relatedPair?: {
    center: KnowledgeCard;
    other: KnowledgeCard;
    removals: { branchId: string; cardId: string; pruneIfEmpty: boolean }[];
  };
}

/** Ends the link; both cards stay. */
export async function removeLink(link: CardLink): Promise<KnowledgeGraph> {
  if (link.relatedPair && link.relatedPair.removals.length > 0) {
    let graph: KnowledgeGraph | null = null;
    for (const r of link.relatedPair.removals) {
      graph = r.pruneIfEmpty
        ? await knowledgeApi.deleteKnowledgeBranch(r.branchId)
        : await knowledgeApi.removeFromKnowledgeBranch(r.branchId, r.cardId);
    }
    return graph!;
  }
  const { lower, branches: [first, ...rest] } = link;
  let graph = await knowledgeApi.removeFromKnowledgeBranch(first.id, lower.id);
  for (const branch of rest) graph = await knowledgeApi.removeFromKnowledgeBranch(branch.id, lower.id);
  return graph;
}

export type CardDialog =
  | { type: "create"; workspaceId?: string }
  | { type: "add"; card: KnowledgeCard; branchId?: string; onAdded?: (branchId: string) => void }
  | { type: "names"; card: KnowledgeCard }
  /** `toTitle` fills in the card to move under; without `fromBranchId` it is only added there. */
  | { type: "move"; card: KnowledgeCard; fromBranchId?: string; toTitle?: string }
  | { type: "merge"; card: KnowledgeCard }
  | { type: "delete"; card: KnowledgeCard }
  | { type: "trash"; card: KnowledgeCard; link: CardLink }
  | { type: "newBranch"; card: KnowledgeCard; onAdded?: (branchId: string) => void }
  | { type: "renameBranch"; card: KnowledgeCard; branchId: string }
  | { type: "deleteBranch"; card: KnowledgeCard; branchId: string };

interface CardDialogsProps {
  dialog: CardDialog;
  cards: Map<string, KnowledgeCard>;
  onClose: () => void;
  /** Runs a change and shows its result; rejects when the change failed. `closeText` is for changes to texts. */
  onChange: <T extends KnowledgeGraph>(change: () => Promise<T>, closeText?: boolean) => Promise<T>;
  onCreated: (cardId: string) => void;
  onMessage?: (msg: string) => void;
}

type Kind = "child" | "related";
const NEW_BRANCH = "";
const MAX_SUGGESTIONS = 6;

interface BranchChoice {
  id: string;
  title: string;
  kind: Kind;
}

export const CardDialogs: React.FC<CardDialogsProps> = (props) => {
  const { dialog, cards, onClose, onChange, onCreated } = props;
  const { t } = useI18n();
  const [failure, setFailure] = useState("");
  const all = [...cards.values()];

  const confirm = async (change: () => Promise<KnowledgeGraph>, closeText = false) => {
    try {
      await onChange(change, closeText);
      onClose();
    } catch (err) {
      setFailure(err instanceof Error ? err.message : String(err));
    }
  };

  switch (dialog.type) {
    case "create":
      return (
        <RenameModal
          open
          title={t("knowledge.newCard")}
          fieldLabel={t("knowledge.cardName")}
          currentName=""
          onCancel={onClose}
          onConfirm={async (name) => {
            const taken = findByName(all, name);
            if (taken) throw new Error(t("knowledge.nameTaken", { title: taken.title }));
            const { card_id } = await onChange(() => knowledgeApi.createKnowledgeCard(name, dialog.workspaceId));
            onClose();
            onCreated(card_id);
          }}
        />
      );
    case "add":
    case "move":
      return <PlaceDialog {...props} dialog={dialog} />;
    case "names":
      return <NamesDialog {...props} dialog={dialog} />;
    case "merge":
      return <MergeDialog {...props} dialog={dialog} />;
    case "trash":
    case "delete": {
      const { card } = dialog;
      const places = (["child", "related"] as const).flatMap(
        (kind) => listedBy(all, kind).get(card.id) || []
      );
      const names = [...new Set(places)].map((c) => `「${c.title}」`).join("");
      const effects = [
        dialog.type === "delete"
          ? t("knowledge.deleteMessage", { title: card.title })
          : t("knowledge.trashDeletes"),
        names && t("knowledge.deletePlaces", { places: names }),
        card.branches.length > 0 && t("knowledge.deleteKeepsChildren"),
      ]
        .filter(Boolean)
        .join(" ");
      if (dialog.type === "trash") {
        const { link } = dialog;
        const isUnlink = Boolean(link.relatedPair);
        return (
          <ModalDialog
            open
            title={t("knowledge.trashTitle", { title: card.title })}
            className="modal-dialog--narrow"
            onClose={onClose}
            footer={
              <>
                <button type="button" onClick={onClose}>
                  {t("common.cancel")}
                </button>
                <button
                  type="button"
                  className="danger-solid"
                  onClick={() => void confirm(() => deleteCardWithUndo(t, card.id), true)}
                >
                  {t("knowledge.deleteCard")}
                </button>
                <button
                  type="button"
                  className="primary"
                  autoFocus
                  onClick={() => void confirm(() => removeLink(link))}
                >
                  {t(isUnlink ? "knowledge.onlyUnlink" : "knowledge.onlyTakeOut")}
                </button>
              </>
            }
          >
            <div className="kg-form">
              <div>
                <strong>{t(isUnlink ? "knowledge.onlyUnlink" : "knowledge.onlyTakeOut")}</strong>
                {isUnlink && link.relatedPair
                  ? t("knowledge.onlyUnlinkEffect", {
                      other: link.relatedPair.other.title,
                      center: link.relatedPair.center.title,
                    })
                  : t("knowledge.onlyTakeOutEffect", {
                      lower: link.lower.title,
                      upper: link.upper.title,
                      branch: link.branches.map((b) => b.title).join("、"),
                    })}
              </div>
              <div>
                <strong>{t("knowledge.deleteCard")}</strong>
                {t("knowledge.colon")}
                {effects}
              </div>
              {failure && <div className="status-inline status-inline--error">{failure}</div>}
            </div>
          </ModalDialog>
        );
      }
      return (
        <ConfirmModal
          open
          title={t("knowledge.deleteCard")}
          message={failure || effects}
          confirmLabel={t("common.delete")}
          onCancel={onClose}
          onConfirm={() => void confirm(() => deleteCardWithUndo(t, card.id), true)}
        />
      );
    }
    case "newBranch":
      return <NewBranchDialog {...props} dialog={dialog} />;
    case "renameBranch": {
      const branch = dialog.card.branches.find((b) => b.id === dialog.branchId);
      return (
        <RenameModal
          open
          title={t("knowledge.renameBranch")}
          fieldLabel={t("knowledge.branchName")}
          currentName={branch?.title || ""}
          onCancel={onClose}
          onConfirm={async (name) => {
            if (dialog.card.branches.some((b) => b.id !== dialog.branchId && b.title === name)) {
              throw new Error(t("knowledge.branchTaken", { title: name }));
            }
            await onChange(() => knowledgeApi.renameKnowledgeBranch(dialog.branchId, name));
            onClose();
          }}
        />
      );
    }
    case "deleteBranch": {
      const branch = dialog.card.branches.find((b) => b.id === dialog.branchId);
      return (
        <ConfirmModal
          open
          title={t("knowledge.deleteBranch")}
          message={failure || t("knowledge.deleteBranchMessage", { title: branch?.title || "" })}
          confirmLabel={t("common.delete")}
          onCancel={onClose}
          onConfirm={() => void confirm(() => knowledgeApi.deleteKnowledgeBranch(dialog.branchId))}
        />
      );
    }
  }
};

/** Form shell shared by the dialogs below: error line, cancel and submit. */
const FormDialog: React.FC<{
  title: string;
  submitLabel: string;
  canSubmit: boolean;
  onSubmit: () => Promise<void>;
  onClose: () => void;
  children: React.ReactNode;
}> = ({ title, submitLabel, canSubmit, onSubmit, onClose, children }) => {
  const { t } = useI18n();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const submit = async () => {
    if (!canSubmit || busy) return;
    setBusy(true);
    setError("");
    try {
      await onSubmit();
      onClose();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
      setBusy(false);
    }
  };
  return (
    <ModalDialog
      open
      title={title}
      busy={busy}
      className="modal-dialog--narrow"
      onClose={onClose}
      onSubmit={() => void submit()}
      footer={
        <>
          <button type="button" disabled={busy} onClick={onClose}>
            {t("common.cancel")}
          </button>
          <button type="submit" className="primary" disabled={busy || !canSubmit}>
            {submitLabel}
          </button>
        </>
      }
    >
      <div className="kg-form">
        {children}
        {error && <div className="status-inline status-inline--error">{error}</div>}
      </div>
    </ModalDialog>
  );
};

/** A name field with matching cards under it. Picking one fills in its title. */
const CardField: React.FC<{
  label: string;
  cards: KnowledgeCard[];
  value: string;
  onChange: (value: string) => void;
}> = ({ label, cards, value, onChange }) => {
  const id = useId();
  const chosen = findByName(cards, value);
  const matches = searchCards(cards, value).filter((c) => c !== chosen);
  return (
    <div className="field">
      <label className="field-label" htmlFor={id}>
        {label}
      </label>
      <input
        id={id}
        type="text"
        autoFocus
        autoComplete="off"
        value={value}
        onChange={(e) => onChange(e.target.value)}
      />
      {!chosen && matches.length > 0 && (
        <div className="kg-suggestions">
          {matches.slice(0, MAX_SUGGESTIONS).map((card) => (
            <button key={card.id} type="button" onClick={() => onChange(card.title)}>
              {card.title}
            </button>
          ))}
        </div>
      )}
    </div>
  );
};

const BranchField: React.FC<{
  owner: KnowledgeCard;
  value: BranchChoice;
  onChange: (value: BranchChoice) => void;
}> = ({ owner, value, onChange }) => {
  const { t } = useI18n();
  const kindLabel = (kind: Kind) => t(kind === "child" ? "knowledge.kindChild" : "knowledge.kindRelated");
  return (
    <>
      <div className="field">
        <span className="field-label">{t("knowledge.branch")}</span>
        <CustomSelect
          ariaLabel={t("knowledge.branch")}
          value={value.id}
          options={[
            ...owner.branches.map((b) => ({ value: b.id, label: `${b.title}（${kindLabel(b.kind)}）` })),
            { value: NEW_BRANCH, label: t("knowledge.newBranch") },
          ]}
          onChange={(id) => {
            const branch = owner.branches.find((b) => b.id === id);
            onChange(branch ? { ...branch } : { id: NEW_BRANCH, title: "", kind: "child" });
          }}
        />
      </div>
      {value.id === NEW_BRANCH && (
        <>
          <label className="field">
            <span className="field-label">{t("knowledge.branchName")}</span>
            <input
              type="text"
              placeholder={t("knowledge.branchExample")}
              value={value.title}
              onChange={(e) => onChange({ ...value, title: e.target.value })}
            />
          </label>
          <div className="field">
            <span className="field-label">{t("knowledge.kind")}</span>
            <CustomSelect
              ariaLabel={t("knowledge.kind")}
              value={value.kind}
              options={[
                { value: "child", label: t("knowledge.kindChildLong") },
                { value: "related", label: t("knowledge.kindRelatedLong") },
              ]}
              onChange={(kind) => onChange({ ...value, kind: kind as Kind })}
            />
          </div>
        </>
      )}
    </>
  );
};

/** Lists a card under another one: a new or known card here, or this card somewhere else. */
const PlaceDialog: React.FC<
  CardDialogsProps & { dialog: CardDialog & { type: "add" | "move" } }
> = ({ dialog, cards, onClose, onChange }) => {
  const { t } = useI18n();
  const all = [...cards.values()];
  const moving = dialog.type === "move";
  const fromBranch = moving
    ? all.flatMap((c) => c.branches).find((b) => b.id === dialog.fromBranchId)
    : undefined;

  const firstChoice = (owner: KnowledgeCard | undefined): BranchChoice => {
    const known = moving
      ? owner?.branches.find((b) => (fromBranch ? b.title === fromBranch.title : b.kind === "child"))
      : owner?.branches.find((b) => b.id === dialog.branchId) || owner?.branches[0];
    if (known) return { ...known };
    return { id: NEW_BRANCH, title: fromBranch?.title || "", kind: fromBranch?.kind || "child" };
  };

  const staying = moving && !dialog.fromBranchId;
  const [name, setName] = useState((moving && dialog.toTitle) || "");
  const [branch, setBranch] = useState(() => firstChoice(moving ? findByName(all, name) : dialog.card));
  const found = findByName(all, name);
  const owner = moving ? found : dialog.card;
  const placed = moving ? dialog.card : found;

  const known = owner?.branches.find((b) =>
    branch.id === NEW_BRANCH ? b.title === branch.title.trim() : b.id === branch.id
  );
  const kind = known?.kind || branch.kind;
  const problem = (() => {
    if (!owner || !placed) return "";
    if (owner.id === placed.id) return t("knowledge.sameCard");
    if (known?.card_ids.includes(placed.id)) {
      return t("knowledge.alreadyThere", { title: placed.title, branch: known.title });
    }
    if (kind === "child" && isAbove(cards, placed.id, owner.id)) {
      return t("knowledge.alreadyAbove", { upper: placed.title, lower: owner.title });
    }
    return "";
  })();
  const hint =
    moving || !name.trim()
      ? ""
      : found
        ? t("knowledge.usesExisting", { title: found.title })
        : t("knowledge.makesNew", { title: name.trim() });

  return (
    <FormDialog
      title={t(
        staying ? "knowledge.placeTitle" : moving ? "knowledge.moveTitle" : "knowledge.addTitle",
        { title: dialog.card.title }
      )}
      submitLabel={t(moving && !staying ? "knowledge.move" : "knowledge.add")}
      canSubmit={Boolean(owner && (moving || name.trim()) && branch.title.trim() && !problem)}
      onClose={onClose}
      onSubmit={async () => {
        if (!owner) return;
        const { cards: updated } = await onChange(() =>
          knowledgeApi.placeKnowledgeCard({
            owner_id: owner.id,
            ...(placed ? { card_id: placed.id } : { title: name.trim() }),
            ...(known ? { branch_id: known.id } : { branch_title: branch.title.trim(), kind }),
            ...(moving && dialog.fromBranchId ? { from_branch_id: dialog.fromBranchId } : {}),
          })
        );
        if (dialog.type === "add") {
          const branches = updated.find((c) => c.id === owner.id)?.branches;
          const added = branches?.find((b) => b.title === branch.title.trim());
          if (added) dialog.onAdded?.(added.id);
        }
      }}
    >
      <CardField
        label={t(staying ? "knowledge.placeUnder" : moving ? "knowledge.moveUnder" : "knowledge.cardName")}
        cards={all.filter((c) => c.id !== dialog.card.id)}
        value={name}
        onChange={(value) => {
          setName(value);
          if (moving) setBranch(firstChoice(findByName(all, value)));
        }}
      />
      {(problem || hint) && (
        <div className={problem ? "status-inline status-inline--error" : "muted"}>{problem || hint}</div>
      )}
      {owner && <BranchField owner={owner} value={branch} onChange={setBranch} />}
    </FormDialog>
  );
};

const NamesDialog: React.FC<CardDialogsProps & { dialog: CardDialog & { type: "names" } }> = ({
  dialog: { card },
  cards,
  onClose,
  onChange,
}) => {
  const { t } = useI18n();
  const [title, setTitle] = useState(card.title);
  const [aliases, setAliases] = useState(card.aliases.join("\n"));
  const names = aliases.split("\n").map((n) => n.trim()).filter(Boolean);
  const others = [...cards.values()].filter((c) => c.id !== card.id);
  const taken = [title, ...names].map((n) => findByName(others, n)).find(Boolean);
  return (
    <FormDialog
      title={t("knowledge.names")}
      submitLabel={t("common.save")}
      canSubmit={Boolean(title.trim()) && !taken}
      onClose={onClose}
      onSubmit={async () => {
        await onChange(() => knowledgeApi.renameKnowledgeCard(card.id, title.trim(), names));
      }}
    >
      <label className="field">
        <span className="field-label">{t("knowledge.cardName")}</span>
        <input type="text" autoFocus value={title} onChange={(e) => setTitle(e.target.value)} />
      </label>
      <label className="field">
        <span className="field-label">{t("knowledge.aliases")}</span>
        <textarea rows={4} value={aliases} onChange={(e) => setAliases(e.target.value)} />
      </label>
      {taken && (
        <div className="status-inline status-inline--error">
          {t("knowledge.nameTakenMerge", { title: taken.title })}
        </div>
      )}
    </FormDialog>
  );
};

const MergeDialog: React.FC<CardDialogsProps & { dialog: CardDialog & { type: "merge" } }> = ({
  dialog: { card },
  cards,
  onClose,
  onChange,
  onMessage,
}) => {
  const { t, lang } = useI18n();
  const [name, setName] = useState("");
  const others = [...cards.values()].filter((c) => c.id !== card.id);
  const target = findByName(others, name);
  return (
    <FormDialog
      title={t("knowledge.mergeTitle", { title: card.title })}
      submitLabel={t("knowledge.merge")}
      canSubmit={Boolean(target)}
      onClose={onClose}
      onSubmit={async () => {
        if (!target) return;
        const res = await onChange(() => knowledgeApi.mergeKnowledgeCard(card.id, target.id), true);
        const s = res.merge_summary;
        if (!s || !onMessage) return;
        const parts: string[] = [];
        const sep = lang === "zh" ? "、" : ", ";
        if (s.deduped_parent_branches.length > 0) {
          parts.push(
            t("knowledge.mergeDedupParents", {
              items: s.deduped_parent_branches
                .map((d) => `${d.parent_title}/${d.removed_branch_title}`)
                .join(sep),
            })
          );
        }
        if (s.deduped_child_items.length > 0) {
          parts.push(
            t("knowledge.mergeDedupChildren", {
              items: s.deduped_child_items
                .map((d) =>
                  lang === "zh"
                    ? `${d.card_title}（${d.removed_branch_title}）`
                    : `${d.card_title} (${d.removed_branch_title})`
                )
                .join(sep),
            })
          );
        }
        if (s.renamed_branches.length > 0) {
          parts.push(
            t("knowledge.mergeRenamedBranches", {
              items: s.renamed_branches.map((r) => `${r.old_title} → ${r.new_title}`).join(sep),
            })
          );
        }
        if (s.warnings && s.warnings.length > 0) {
          parts.push(...s.warnings);
        }
        if (parts.length > 0) {
          onMessage(t("knowledge.mergeNotice", { details: parts.join(lang === "zh" ? "；" : "; ") }));
        }
      }}
    >
      <CardField label={t("knowledge.mergeInto")} cards={others} value={name} onChange={setName} />
      {target && (
        <div className="muted">
          {t("knowledge.mergeHint", { source: card.title, target: target.title })}
        </div>
      )}
    </FormDialog>
  );
};

const NewBranchDialog: React.FC<
  CardDialogsProps & { dialog: CardDialog & { type: "newBranch" } }
> = ({ dialog: { card, onAdded }, onClose, onChange }) => {
  const { t } = useI18n();
  const [title, setTitle] = useState("");
  const [kind, setKind] = useState<Kind>("child");
  const trimmed = title.trim();
  const taken = trimmed ? card.branches.some((b) => b.title === trimmed) : false;
  return (
    <FormDialog
      title={t("knowledge.newBranchTitle", { title: card.title })}
      submitLabel={t("knowledge.createBranch")}
      canSubmit={Boolean(trimmed) && !taken}
      onClose={onClose}
      onSubmit={async () => {
        const res = await onChange(() => knowledgeApi.createKnowledgeBranch(card.id, trimmed, kind));
        onAdded?.(res.branch_id);
      }}
    >
      <label className="field">
        <span className="field-label">{t("knowledge.branchName")}</span>
        <input
          type="text"
          autoFocus
          placeholder={t("knowledge.branchExample")}
          value={title}
          onChange={(e) => setTitle(e.target.value)}
        />
      </label>
      <div className="field">
        <span className="field-label">{t("knowledge.kind")}</span>
        <CustomSelect
          ariaLabel={t("knowledge.kind")}
          value={kind}
          options={[
            { value: "child", label: t("knowledge.kindChildLong") },
            { value: "related", label: t("knowledge.kindRelatedLong") },
          ]}
          onChange={(next) => setKind(next as Kind)}
        />
      </div>
      {taken && (
        <div className="status-inline status-inline--error">
          {t("knowledge.branchTaken", { title: trimmed })}
        </div>
      )}
    </FormDialog>
  );
};
