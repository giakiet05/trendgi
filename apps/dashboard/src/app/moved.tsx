import { Navigate, useLocation } from 'react-router';

/**
 * Keep links to renamed admin routes working (plan v0.4 section 3.6): replace the path prefix, keep the rest and the query.
 * @param from Old path prefix.
 * @param to New path prefix.
 */
export function MovedTo({ from, to }: { from: string; to: string }) {
  const { pathname, search } = useLocation();
  return <Navigate replace to={`${to}${pathname.slice(from.length)}${search}`}/>;
}
