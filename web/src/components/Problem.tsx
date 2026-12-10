import { Link } from "react-router-dom";
import type { ApiError } from "../api";
import { Empty } from "./ui";

/** What to show when an API call fails: signed out, not found, no data yet, or a network problem. */
export function Problem({ error, reload }: { error: ApiError; reload?: () => void }) {
  if (error.status === 401) {
    return (
      <Empty title="Your sign-in has ended">
        <a className="button" href="/auth/login">Sign in with Discord</a>
      </Empty>
    );
  }
  if (error.status === 404) {
    return (
      <Empty title="Not found">
        This isn't part of the squad's data. The player may have unlinked their account. <Link to="/">Back to the overview</Link>
      </Empty>
    );
  }
  if (error.code === "no_data") {
    return (
      <Empty title="No squad data yet">
        The bot publishes data during its scheduled syncs. Check back after the first one finishes.
      </Empty>
    );
  }
  return (
    <Empty title="Couldn't load this page">
      {error.message}{" "}
      {reload && (
        <button type="button" className="button button-quiet" onClick={reload}>
          Try again
        </button>
      )}
    </Empty>
  );
}
