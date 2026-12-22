// The sign-in page. It only says why somebody is here; the server does the rest.
const REASONS = {
  not_allowed: 'That Google account is not on the band list. Try another account, or ask Paolo to add it.',
  expired: 'That took too long. Sign in again.',
};

const code = new URLSearchParams(location.search).get('error');
if (code) {
  const box = document.getElementById('problem');
  box.textContent = REASONS[code] || 'Google sign-in did not finish. Try again.';
  box.hidden = false;
}
