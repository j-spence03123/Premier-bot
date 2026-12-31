
const MESSAGES: Record<string, string> = {
  "not-member": "That Discord account isn't a member of the squad's server, so it can't see the site.",
  pending: "You've joined the squad's server but haven't accepted its rules yet. Do that in Discord, then try again.",
  busy: "Too many sign-ins just now. Try again in a minute.",
  cancelled: "Sign-in was cancelled or expired. Try again.",
  failed: "Discord didn't accept that sign-in. Try again.",
  unavailable: "Discord couldn't be reached. Try again in a minute.",
};

export function SignIn({ siteName }: { siteName: string }) {
  const reason = new URLSearchParams(window.location.search).get("signin") ?? "";
  const message = MESSAGES[reason];
  return (
    <main className="signin">
      <div className="signin-card">
        <h1>{siteName}</h1>
        <p className="muted">The squad's ranks, recent form and match history. Members of the squad's Discord server only.</p>
        {message && (
          <p className="notice" role="alert">
            {message}
          </p>
        )}
        <a className="button button-discord" href="/auth/login">
          Sign in with Discord
        </a>
        <p className="small muted">
          The site asks Discord for your username and whether you're in the server. Nothing is posted for you.
        </p>
      </div>
    </main>
  );
}
