// One navigation only. Never persist document pixels or put them in the URL.
let pending: { owner:string; sid:string; file:File; prompt:string } | undefined;

export function preparePage(owner:string, sid:string, file:File, prompt:string) {
  const item = {owner,sid,file,prompt};
  pending = item;
  setTimeout(()=>{if (pending === item) pending = undefined;},60000);
}

export function takePage(owner:string, sid:string) {
  if (pending?.owner !== owner || pending.sid !== sid) return;
  const item = pending;
  pending = undefined;
  return item;
}
