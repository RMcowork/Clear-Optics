// Voice messages: hold the mic and speak; releasing it sends. A short tap starts instead, and
// the next tap sends. The clip goes through the upload form, so the server transcribes it; the
// transcript comes back in the text box and is sent to the agent from there.
(function () {
  "use strict";
  var LIMIT = 60; // seconds
  var HOLD = 500; // ms: a shorter press is a tap
  var AWAY = 90; // px from the button: releasing there cancels
  var SPOKEN = "voice-send"; // remembers, across the reload, that a recording is waiting to be sent
  var HELD_TEXT = "מקליט… שחררו לשליחה. לביטול גררו החוצה ושחררו.";
  var TAP_TEXT = "מקליט… הקישו שוב לשליחה.";
  var mic = document.getElementById("mic");
  var form = document.getElementById("voice-form");
  var input = document.getElementById("audio");
  var panel = document.getElementById("recorder");
  var status = document.getElementById("record-status");
  var clock = document.getElementById("record-time");
  var cancel = document.getElementById("record-cancel");
  var send = document.getElementById("send");
  var message = document.getElementById("message");
  var hint = document.getElementById("mic-hint");
  if (!mic || !form || !input) return;

  var UNSUPPORTED = "הדפדפן הזה לא יכול להקליט. אפשר להעלות קובץ.";
  var state = "idle", stream = null, recorder = null, chunks = [], timer = null;
  var started = 0, attempt = 0; // a new number for every press, so late events are ignored
  var holding = false, pressed = 0;

  function canAttach() {
    try { return !!new DataTransfer() && typeof File === "function"; } catch (e) { return false; }
  }

  function show(next, text) {
    state = next;
    mic.disabled = next === "transcribing"; // not while asking: it must still hear the release
    send.disabled = next !== "idle";
    mic.classList.toggle("recording", next === "recording");
    mic.setAttribute("aria-label",
      next === "recording" ? "עצירת ההקלטה ושליחה" : "הקלטת הודעה קולית");
    panel.hidden = next === "idle" && !text;
    if (hint) hint.hidden = next !== "idle"; // the status line says it while recording
    status.textContent = text;
    clock.hidden = next !== "recording";
    cancel.hidden = !(next === "asking" || next === "recording");
  }

  function release() { // the microphone is never held between recordings
    clearInterval(timer);
    if (stream) stream.getTracks().forEach(function (track) { track.stop(); });
    stream = null;
  }

  function reset(text) {
    attempt += 1;
    holding = false;
    if (recorder && recorder.state !== "inactive") recorder.stop();
    recorder = null;
    chunks = [];
    release();
    input.value = "";
    show("idle", typeof text === "string" ? text : "");
  }

  function reason(error) {
    var name = error && error.name;
    if (name === "NotAllowedError" || name === "SecurityError")
      return "לא ניתנה הרשאה למיקרופון. אפשר לאשר בהגדרות הדפדפן, או להעלות קובץ.";
    if (name === "NotFoundError" || name === "OverconstrainedError")
      return "לא נמצא מיקרופון במכשיר. אפשר להעלות קובץ.";
    if (name === "NotReadableError" || name === "AbortError")
      return "המיקרופון תפוס או לא זמין. סגרו תוכנה אחרת שמשתמשת בו ונסו שוב.";
    return "לא ניתן להקליט כרגע. אפשר להעלות קובץ.";
  }

  function tick() {
    var seconds = Math.min(LIMIT, Math.floor((Date.now() - started) / 1000));
    var shown = Math.floor(seconds / 60) + ":" + String(seconds % 60).padStart(2, "0");
    clock.textContent = shown + " / 1:00";
    if (seconds >= LIMIT) stop();
  }

  function start() {
    var mine = ++attempt;
    show("asking", "מבקשים גישה למיקרופון…");
    navigator.mediaDevices.getUserMedia({ audio: true }).then(function (got) {
      if (mine !== attempt) { // cancelled while the browser was still asking
        got.getTracks().forEach(function (track) { track.stop(); });
        return;
      }
      stream = got;
      try {
        recorder = new MediaRecorder(stream);
        chunks = [];
        recorder.ondataavailable = function (event) {
          if (mine === attempt && event.data.size) chunks.push(event.data);
        };
        recorder.onstop = function () { if (mine === attempt) upload(); };
        recorder.onerror = function () { if (mine === attempt) reset("ההקלטה נכשלה. נסו שוב."); };
        recorder.start();
      } catch (e) {
        reset(UNSUPPORTED);
        return;
      }
      started = Date.now();
      show("recording", holding ? HELD_TEXT : TAP_TEXT);
      tick();
      timer = setInterval(tick, 250);
    }, function (error) {
      if (mine === attempt) reset(reason(error));
    });
  }

  function stop() {
    if (state !== "recording") return;
    show("transcribing", "מתמלל…");
    clearInterval(timer);
    if (recorder.state !== "inactive") recorder.stop(); // "onstop" uploads
  }

  function upload() {
    release();
    var type = recorder.mimeType || (chunks[0] && chunks[0].type) || "";
    var blob = new Blob(chunks, { type: type });
    if (!blob.size) { reset("לא נקלט קול. נסו שוב."); return; }
    var ending = type.indexOf("mp4") >= 0 ? "m4a" : type.indexOf("ogg") >= 0 ? "ogg" : "webm";
    var files = new DataTransfer();
    files.items.add(new File([blob], "recording." + ending, { type: type.split(";")[0] }));
    input.files = files.files;
    show("transcribing", "מתמלל…");
    try { sessionStorage.setItem(SPOKEN, "1"); } catch (e) { /* then it waits in the box */ }
    form.submit();
  }

  function away(event) {
    var box = mic.getBoundingClientRect();
    var x = event.clientX - (box.left + box.width / 2);
    var y = event.clientY - (box.top + box.height / 2);
    return Math.sqrt(x * x + y * y) > AWAY;
  }

  // The button stays hidden where recording cannot work; the file upload is still there.
  if (!window.isSecureContext) {
    panel.hidden = false;
    status.textContent = "אי אפשר להקליט: הדף לא נטען בחיבור מאובטח. אפשר להעלות קובץ.";
    return;
  }
  if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia || !window.MediaRecorder || !canAttach()) {
    panel.hidden = false;
    status.textContent = UNSUPPORTED;
    return;
  }
  mic.hidden = false;
  if (hint) hint.hidden = false;
  mic.addEventListener("pointerdown", function (event) {
    if (event.button) return; // the main button, a finger or a pen
    if (state === "recording") { stop(); return; }
    if (state !== "idle") return;
    holding = true;
    pressed = Date.now();
    try { mic.setPointerCapture(event.pointerId); } catch (e) { /* the release is still heard over the button */ }
    start();
  });
  mic.addEventListener("pointerup", function (event) {
    if (!holding) return;
    holding = false;
    if (away(event)) { reset("ההקלטה בוטלה."); return; }
    var tapped = Date.now() - pressed < HOLD;
    if (state !== "recording") return; // still asking for permission: a tap will send
    if (tapped) show("recording", TAP_TEXT); else stop();
  });
  mic.addEventListener("pointercancel", function () { // the system took the touch: send nothing
    if (!holding) return;
    holding = false;
    if (state === "recording") show("recording", TAP_TEXT);
  });
  mic.addEventListener("contextmenu", function (event) { event.preventDefault(); });
  mic.addEventListener("click", function (event) {
    if (event.detail) return; // a pointer: handled above. This is the keyboard.
    if (state === "idle") start(); else stop();
  });
  cancel.addEventListener("click", function () { reset(); });
  form.addEventListener("submit", function () { // a file chosen by hand is checked, not sent
    try { sessionStorage.removeItem(SPOKEN); } catch (e) { /* nothing was stored */ }
  });
  window.addEventListener("pagehide", release);
  window.addEventListener("pageshow", function (event) { if (event.persisted) reset(); });

  // A recording was just transcribed: send it, as releasing the button asked. An empty box
  // means the transcription failed, and a full one that the text was cut: the chat says so,
  // and it waits to be completed.
  var spoken = false;
  try {
    spoken = sessionStorage.getItem(SPOKEN) === "1";
    sessionStorage.removeItem(SPOKEN);
  } catch (e) { /* no storage: the transcript waits in the box */ }
  if (spoken && message && message.value.trim() && message.value.length < message.maxLength) {
    send.click();
    show("transcribing", "שולח…");
  }
})();
