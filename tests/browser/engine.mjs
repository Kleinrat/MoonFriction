import {chromium, firefox, webkit} from 'playwright-core';

const engine = process.env.MF_BROWSER ?? 'chrome';

export function launch() {
  switch (engine) {
    case 'chrome': return chromium.launch({channel:'chrome'});
    case 'webkit': return webkit.launch();
    case 'firefox': return firefox.launch();
    default: throw Error('MF_BROWSER must be chrome, webkit or firefox');
  }
}

// WebKit rejects even file:// navigations when Playwright emulates offline
// mode. All engines also intercept HTTP(S) and fail on unexpected requests.
export function simulateOffline(offline) {
  return offline && engine !== 'webkit';
}
