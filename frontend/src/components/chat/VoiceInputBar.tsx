import type { VoicePhase } from "../reminders/useVoiceInput";

type Props = {
  phase: VoicePhase; seconds: number; level: number; text: string;
  stop: () => void; cancel: () => void;
};

export default function VoiceInputBar(p: Props) {
  if (p.phase === "idle") return null;
  const recording = p.phase === "recording";
  return <div className="zs-voice-bar" data-recording={recording}>
    <div className="zs-voice-status">
      <span className="zs-voice-wave" aria-hidden="true">
        {[.45,.8,1,.65,.9,.5,.75].map((scale,i)=><i key={i} style={{height:recording ? 4 + Math.min(1,p.level)*24*scale : 4}}/>)}
      </span>
      <span role="status">{recording ? "正在聆听" : "正在转成文字…"}</span>
      <time>{Math.floor(p.seconds/60).toString().padStart(2,"0")}:{(p.seconds%60).toString().padStart(2,"0")}</time>
    </div>
    {p.text && <p className="zs-voice-partial">{p.text}</p>}
    <div className="zs-voice-actions">
      <button onClick={p.cancel} aria-label="取消录音">取消</button>
      {recording && <button onClick={p.stop} className="zs-voice-finish"><i aria-hidden="true"/>说完了</button>}
    </div>
  </div>;
}
