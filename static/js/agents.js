"use strict";
// /docs/agents workbench: run a chosen example through the browser session's /api/decisions and show the raw reply.
(() => {
  const $ = (id) => document.getElementById(id);
  if (!document.querySelector("[data-agent-bench]")) return;
  let selected = "ramen";
  let response = null;
  let csrf = "";
  let controller = null;
  let generation = 0;
  const body = () => window.SnapExamples.get(selected);
  const live = (message) => {
    if ($("sp-live")) $("sp-live").textContent = message;
  };
  const showRequest = () => {
    $("agent-request").firstElementChild.textContent = JSON.stringify(body(), null, 2);
  };
  function clearResponse() {
    response = null;
    $("agent-response").firstElementChild.textContent = "";
    $("agent-response-block").hidden = true;
    $("agent-summary").hidden = true;
  }
  function setBusy(on) {
    $("agent-run").dataset.busy = String(on);
    $("agent-run").setAttribute("aria-disabled", String(on));
  }
  document.querySelectorAll("[data-agent-example]").forEach((button) =>
    button.addEventListener("click", () => {
      generation++;
      controller?.abort();
      setBusy(false);
      selected = button.dataset.agentExample;
      document
        .querySelectorAll("[data-agent-example]")
        .forEach((other) => other.setAttribute("aria-pressed", String(other === button)));
      clearResponse();
      showRequest();
      $("agent-status").textContent = "예시를 골랐어요. 실행하면 실제 응답을 볼 수 있어요.";
    }),
  );
  async function run() {
    if ($("agent-run").dataset.busy === "true") return;
    controller?.abort();
    controller = new AbortController();
    const current = ++generation;
    const deadline = setTimeout(() => controller.abort(), 20000);
    setBusy(true);
    clearResponse();
    $("agent-status").textContent = "입력한 조건으로 판단하고 있어요.";
    try {
      if (!csrf) {
        const boot = await fetch("/api/bootstrap", { credentials: "same-origin", signal: controller.signal });
        const json = await boot.json();
        if (!boot.ok || json.status !== "success") throw Error(json.message || "실행을 준비하지 못했어요.");
        csrf = json.data.csrf_token;
      }
      const res = await fetch("/api/decisions", {
        method: "POST",
        credentials: "same-origin",
        headers: { "Content-Type": "application/json", "X-CSRF-Token": csrf },
        body: JSON.stringify(body()),
        signal: controller.signal,
      });
      const data = await res.json();
      if (current !== generation) return;
      if (!res.ok || data.status !== "success") throw Error(data.message || "판단 요청을 처리하지 못했어요.");
      response = data.data;
      $("agent-response").firstElementChild.textContent = JSON.stringify(response, null, 2);
      $("agent-response-block").hidden = false;
      const verdict = {
        ready: "입력 조건에 맞는 후보가 있어요.",
        needs_verification: "확인이 필요한 조건이 있어요.",
        no_match: "조건에 맞는 후보가 없어요.",
      }[response.status] || response.status;
      $("agent-summary").textContent = `${response.is_example ? "예시 입력 결과예요. " : ""}${verdict} 상위 후보 ${response.shortlist.length}개와 확인할 점 ${response.checks.length}개를 돌려받았어요.`;
      $("agent-summary").hidden = false;
      $("agent-status").textContent = "판단 엔진의 실제 응답을 받았어요.";
      live("판단 엔진의 실제 응답을 받았어요.");
    } catch (error) {
      if (current !== generation) return;
      $("agent-status").textContent =
        error.name === "AbortError" ? "응답을 받지 못했어요. 다시 실행해 주세요." : `실행하지 못했어요. ${error.message}`;
    } finally {
      clearTimeout(deadline);
      if (current === generation) setBusy(false);
    }
  }
  $("agent-run").addEventListener("click", run);
  const download = (value, name) => {
    const url = URL.createObjectURL(new Blob([JSON.stringify(value, null, 2)], { type: "application/json" }));
    const a = document.createElement("a");
    a.href = url;
    a.download = name;
    a.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
    live("파일을 내려받기 시작했어요.");
  };
  $("agent-download-request").addEventListener("click", () => download(body(), "request.json"));
  $("agent-download-response").addEventListener("click", () => response && download(response, "response.json"));
  showRequest();
})();
