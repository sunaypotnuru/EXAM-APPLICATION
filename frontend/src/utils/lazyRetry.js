import { lazy } from 'react';

/**
 * Wraps React.lazy() with automatic retries and cache-busting on chunk load failure.
 * When a network glitch or newly deployed bundle causes a dynamic import to fail,
 * this function automatically retries the import up to maxRetries before giving up.
 */
export function lazyRetry(componentImport, maxRetries = 3, intervalMs = 1000) {
  return lazy(() => {
    return new Promise((resolve, reject) => {
      let attempts = 0;

      const tryImport = () => {
        attempts += 1;
        componentImport()
          .then(resolve)
          .catch((error) => {
            const isChunkError =
              error?.message &&
              (error.message.includes('dynamically imported module') ||
                error.message.includes('Loading chunk') ||
                error.message.includes('Importing a module script failed') ||
                error.message.includes('Failed to fetch'));

            if (attempts < maxRetries) {
              const backoff = intervalMs * Math.pow(1.5, attempts - 1);
              setTimeout(tryImport, backoff);
            } else if (isChunkError && typeof window !== 'undefined' && !sessionStorage.getItem('uai_chunk_reloaded')) {
              // One-time automatic hard refresh if an old chunk was requested after deployment
              try {
                sessionStorage.setItem('uai_chunk_reloaded', '1');
                window.location.reload(true);
                setTimeout(() => reject(error), 1500);
              } catch {
                reject(error);
              }
            } else {
              reject(error);
            }
          });
      };

      tryImport();
    });
  });
}
