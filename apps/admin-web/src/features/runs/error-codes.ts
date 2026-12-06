/** Plain-language meaning of scraper and pipeline codes that are hard to read on their own (v0.5 round 1). */
const explanations: Record<string, string> = {
  POLL_UNAVAILABLE: 'The server lost track of the scraper poll, usually because the scraper restarted mid-run. Items it published before that are in Kafka; the log shows how far it got.',
  ACCEPTANCE_UNKNOWN: 'The scraper did not confirm it accepted the command, so the server cannot tell whether it ran.',
  CHALLENGE_REQUIRED: 'The site showed a CAPTCHA or verification page. Solve it in the remote viewer, then run again.',
  CHALLENGE: 'The site showed a CAPTCHA or verification page for this target.',
  LOGIN_REQUIRED: 'The site asked to log in; the target could not be read anonymously.',
  AUTH_REQUIRED: 'The site asked to log in; the target could not be read anonymously.',
  RATE_LIMITED: 'The site limited the request rate; the scraper stopped this target to avoid a block.',
  TARGET_TIMEOUT: 'This target took longer than its time budget and was stopped.',
  POLL_TIMEOUT: 'The whole run reached its time budget; remaining targets were not collected.',
  TARGET_UNAVAILABLE: 'The page or channel could not be opened (removed, private or temporarily down).',
  PUBLISH_FAILED: 'Kafka did not confirm every item. Confirmed items stay in Kafka; the rest are collected again on the next run.',
  ITEM_LIMIT_REACHED: 'The target hit its per-run item limit; newer items wait for the next run.',
};

/**
 * Explain a code, including the transcript circuit breaker codes (`CIRCUIT_OPEN_<reason>`).
 *
 * @param code Error code from a run, a target line or a log field.
 * @returns A sentence, or null when the code is self-explanatory or unknown.
 */
export function explainCode(code: string | null | undefined): string | null {
  if (!code) return null;
  if (code.startsWith('CIRCUIT_OPEN_')) return `Optional transcript fetching was switched off for the rest of this run after repeated ${code.slice('CIRCUIT_OPEN_'.length).toLowerCase().replaceAll('_', ' ')} errors; posts are still collected.`;
  return explanations[code] ?? null;
}
