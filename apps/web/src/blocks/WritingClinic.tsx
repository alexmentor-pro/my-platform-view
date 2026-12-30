import type { ViewProps } from "./Views";
import { Highlighted } from "./Views";
import { SharedText } from "./SharedText";

const field = "w-full rounded-lg border border-slate-300 bg-white p-3 text-sm leading-relaxed focus:ring-2 focus:ring-teal-600 disabled:bg-slate-50 disabled:text-slate-800";

export function DraftFields({ id, content, value, onChange, readOnly, highlight, shared, notes, onNote }: ViewProps) {
  const labels: string[] = content.draft_fields;
  const parts: string[] = labels.map((_, i) => value?.parts?.[i] ?? "");
  function edit(index:number, text:string) {
    const next = parts.map((p,i) => index === i ? text : p);
    onChange?.({parts:next, text:next.join("\n\n")});
  }
  return <section className="space-y-4">
    {labels.map((label,i)=><div key={label}>
      <label className="mb-1 block font-semibold text-teal-900" htmlFor={"part-"+id+"-"+i}>{new RegExp("(^|\\D)"+(i+1)+"$").test(label) ? "" : `${i+1} · `}{label}</label>
      {readOnly && !onNote && parts[i] ? <Highlighted text={parts[i]} errors={highlight??[]} marks={notes?.[i]}/> : shared ?
        <SharedText id={"part-"+id+"-"+i} className={"border-slate-300 text-sm "+(label.startsWith("Question number") ? "" : "min-h-32")} text={parts[i]} marks={notes?.[i]}
          onChange={(!readOnly || onNote) && onChange ? v=>edit(i,v) : undefined}
          onMark={onNote && ((start,end,on)=>onNote({field:String(i),start,end,on}))} /> :
        <textarea id={"part-"+id+"-"+i} disabled={readOnly} className={field}
          rows={label.startsWith("Question number") ? 1 : 5} value={parts[i]} onChange={e=>edit(i,e.target.value)} />}
    </div>)}
    {!readOnly && <p className="text-sm text-teal-800">{parts.filter(x=>x.trim()).length} of {labels.length} completed · Complete all fields before submitting.</p>}
  </section>;
}

export function WritingClinic({ id, content, value, onChange, readOnly, highlight, original, originalParts, previewClinic, shared, notes, onNote }: ViewProps) {
  const { criteria, targets, example, fields = [], source_review: book } = content.clinic;
  const v = value ?? {};
  const demo = previewClinic && !original?.trim() && !v.original ? example : "";
  const source = v.original || original || demo;
  const parts:string[] = v.original_parts ?? (demo ? demo.split("\n\n") : originalParts ?? []);
  const ready = !!source?.trim() && (!fields.length || fields.every((_:string,i:number)=>parts[i]?.trim()));
  const marks: string[] = v.ratings ?? [];
  const count = criteria.filter((_:string,i:number) => marks[i]).length;
  const update = (patch:object) => onChange?.({ ...v, ...patch });
  const selected = fields.indexOf(v.target);
  const bySection = !book && fields.length > 0 && targets.every((label:string)=>fields.includes(label));
  return <section className="space-y-5 text-slate-800">
    <div className="rounded-xl bg-teal-50 p-4">
      <div className="text-xs font-bold uppercase tracking-wider text-teal-800">Writing Clinic · Review &amp; Rewrite</div>
      <p className="mt-1 font-semibold">{content.instruction}</p>
    </div>
    {previewClinic && <p className="text-sm text-amber-800">{demo ? "Teacher preview · This example replaces an empty First Draft. Enter your own text on First Draft to try the handoff." : "Teacher preview · Your practice answers stay in this preview."}</p>}
    <div className="rounded-xl border border-slate-200 bg-slate-50 p-4">
      <h3 className="font-semibold">1 · {demo ? "Example first draft" : "Your first draft"} · read only</h3>
      {fields.length && parts.length ? fields.map((s:string,i:number)=><div key={s} className="mt-3">
        <h4 className="text-sm font-semibold text-teal-800">{i+1} · {s}</h4>
        <p className="whitespace-pre-wrap break-words leading-relaxed">{parts[i] || "Awaiting text"}</p>
      </div>) : <p className="mt-2 whitespace-pre-wrap break-words leading-relaxed">{source}</p>}
      {!ready && <p role="status" className="mt-2 rounded-lg border border-amber-300 bg-amber-50 p-3 text-sm">{readOnly ? "The original appears here after the learner hands in First Draft." : "Open First Draft in this lesson and complete every field. In a live lesson, select Hand in there. Come back here to see your work automatically."}</p>}
    </div>
    <fieldset disabled={readOnly || !ready} className="min-w-0">
      <legend className="mb-2 w-full font-semibold">2 · Check your draft <span className="float-right text-sm text-teal-800">{count} / {criteria.length}</span></legend>
      <p className="mb-2 text-sm text-slate-600">Find evidence in your draft for each answer. Choose Partly if the evidence is inconsistent and No if it is missing.</p>
      {criteria.map((criterion:string,i:number)=><div key={criterion} role="group" aria-label={criterion} className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-200 py-3 text-sm">
        <span className="min-w-0 flex-1 basis-64">{criterion}</span>
        <div className="flex gap-1">{["Yes","Partly","No"].map(label=><button type="button" key={label} aria-pressed={marks[i]===label}
          className={"rounded-lg border px-3 py-2 font-medium "+(marks[i]===label ? "border-teal-800 bg-teal-800 text-white":"border-slate-300 bg-white enabled:hover:bg-teal-50")}
          onClick={()=>update({ratings:criteria.map((_:string,j:number)=>i===j?label:marks[j]||"")})}>{label}</button>)}</div>
      </div>)}
    </fieldset>
    <fieldset className="min-w-0 space-y-3" disabled={(readOnly && !onNote) || !ready}>
      <legend className="font-semibold">3 · Review &amp; Rewrite</legend>
      <p className="text-sm leading-relaxed">{content.prompt}</p>
      {!book && <label className="block text-sm font-medium">{bySection ? "Which section will you rewrite?" : "Which feature will you improve first?"}
        <select disabled={readOnly} className={field+" mt-1 font-normal"} value={v.target??""} onChange={e=>update({target:e.target.value})}>
          <option value="">Select a focus…</option>{targets.map((s:string)=><option key={s}>{s}</option>)}
        </select>
      </label>}
      <div className="grid gap-3 sm:grid-cols-2">
        <div className="min-w-0 rounded-xl bg-slate-100 p-4">
          <h4 className="mb-2 font-semibold">{selected>=0 ? v.target : "Original"} · read only</h4>
          <p className="max-h-96 overflow-auto whitespace-pre-wrap break-words text-sm leading-relaxed">{selected>=0 ? parts[selected] : bySection ? "Choose a section above to see it here." : source || "Awaiting draft"}</p>
        </div>
        <div className="min-w-0 rounded-xl border border-teal-200 bg-teal-50 p-4">
          <label className="mb-2 block font-semibold" htmlFor={"revision-"+id}>Your revision</label>
          {book && !readOnly && !v.text && <button type="button" className="mb-2 rounded-lg border border-teal-700 bg-white px-3 py-2 text-sm text-teal-900" onClick={()=>update({text:parts.length ? parts.join(content.clinic.ref==="academic-writing-25" ? " " : "\n\n") : source})}>Copy first draft to edit</button>}
          {readOnly && !onNote ? <div className="max-h-96 overflow-auto text-sm"><Highlighted text={v.text??""} errors={highlight??[]} marks={notes?.text} /></div>
            : shared ? <SharedText id={"revision-"+id} className="min-h-56 border-slate-300 text-sm" text={v.text??""} marks={notes?.text}
                onChange={(book || v.target) && onChange ? text=>update({text}) : undefined} placeholder="Write the improved passage here. Your original stays unchanged."
                onMark={onNote && ((start,end,on)=>onNote({field:"text",start,end,on}))} />
            : <textarea id={"revision-"+id} className={field+" min-h-56"} disabled={!book && !v.target} value={v.text??""} onChange={e=>update({text:e.target.value})} placeholder="Write the improved passage here. Your original stays unchanged."/>}
        </div>
      </div>
    </fieldset>
    {!book && <fieldset className="min-w-0 space-y-2" disabled={readOnly || !ready}>
      <legend className="font-semibold">4 · Explain two improvements</legend>
      <p className="text-sm text-slate-600">For each change, quote the wording before and after the edit. Explain the difference it makes to the reader.</p>
      {[0,1].map(i=><label key={i} className="block text-sm font-medium">Change {i+1}
        <textarea className={field+" mt-1 font-normal"} rows={2} value={v.changes?.[i]??""} onChange={e=>update({changes:[0,1].map(j=>i===j?e.target.value:v.changes?.[j]??"")})}/>
      </label>)}
    </fieldset>}
    {book && !readOnly && <p className="text-sm text-teal-800">Complete the checklist and submit the checked version. The first draft stays unchanged.</p>}
    {!book && !readOnly && <p className="text-sm text-teal-800">Complete all five ratings, choose a focus, write your revision and explain both edits before handing in.</p>}
  </section>;
}
