// A page that sends the browser on as it loads (a parked domain's `onload = () => location.href = "/lander"`, a
// client-side sign-in hop) destroys the page a capture was reading in the middle of it: Chrome answers
// "Execution context was destroyed, most likely because of a navigation". That isn't a failed read: the next
// page is loading. `afterRedirects` waits for it and reads again (a few times, so a chain of hops is followed).

const NAVIGATED = /execution context was destroyed|cannot find context with specified id|inspected target navigated or closed|frame was detached/i;

/** the error is the page moving on (a redirect), not the page failing */
export const isNavigation = (e) => NAVIGATED.test(String(e?.message ?? e ?? ""));

/** `read()` once the page has stopped moving on: up to `tries` reads, `waitMs` apart */
export const afterRedirects = async (read, { tries = 4, waitMs = 1500, sleep = (ms) => new Promise((r) => setTimeout(r, ms)) } = {}) => {
  for (let i = 1; ; i++) {
    try {
      return await read();
    } catch (e) {
      if (i >= tries || !isNavigation(e)) throw e;
      await sleep(waitMs);
    }
  }
};
