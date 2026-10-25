/** Read profile cards observed by the experiment. @param {HTMLAnchorElement[]} links Post links. @param {object} config Exact expected username. @returns {object[]} Visible card observations. */
(links, config) => {
        const expectedUsername = config.expectedUsername;
        const results = [];
        const seen = new Set();
        const normalize = value => (value || '').replace(/\s+/g, ' ').trim();
        for (const link of links) {
            let parsed;
            try { parsed = new URL(link.href); } catch { continue; }
            const match = parsed.pathname.match(new RegExp('^/@([^/]+)/post/([A-Za-z0-9_-]+)/?$'));
            if (!match) continue;
            const cardUsername = decodeURIComponent(match[1]);
            if (expectedUsername && cardUsername.toLowerCase() !== expectedUsername.toLowerCase()) continue;
            if (seen.has(match[2])) continue;
            let card = link;
            let foundCard = false;
            for (let depth = 0; depth < 10 && card; depth++, card = card.parentElement) {
                if (!card.querySelector('time') ||
                    !card.querySelector('[title="Like"], [title="Reply"], [title="Comment"], [title="Repost"], [title="Quote"]')) continue;
                foundCard = true;
                break;
            }
            if (!foundCard) continue;
            const time = card.querySelector('time');
            // An embedded quote must not inherit the enclosing post's timestamp or counters.
            const timestampLink = time.closest('a[href*="/post/"]');
            if (timestampLink) {
                const timestampId = new URL(timestampLink.href).pathname.match(/\/post\/([A-Za-z0-9_-]+)\/?$/)?.[1];
                if (timestampId && timestampId !== match[2]) continue;
            }
            const timeText = normalize(time?.textContent);
            const ignored = new Set([
                cardUsername.toLowerCase(), timeText.toLowerCase(), 'translate', 'see translation',
                "sorry, we're having trouble playing this video.", 'learn more'
            ]);
            const content = [];
            for (const node of card.querySelectorAll('span, div, p')) {
                if (node.children.length !== 0) continue;
                const value = normalize(node.textContent);
                const lowered = value.toLowerCase();
                if (!value || ignored.has(lowered) || /^\d[\d.,]*(?:\s*[KMB])?$/i.test(value)) continue;
                if (!content.includes(value)) content.push(value);
            }
            const controls = [...card.querySelectorAll('[title="Like"], [title="Reply"], [title="Comment"], [title="Repost"], [title="Quote"]')]
                .map(control => ({
                    label: control.getAttribute('title'),
                    nearby: normalize(control.parentElement?.parentElement?.innerText || control.parentElement?.innerText).slice(0, 35)
                }));
            const relatedPosts = [...card.querySelectorAll('a[href*="/post/"]')]
                .map(item => {
                    try { return new URL(item.href).pathname.match(/\/post\/([A-Za-z0-9_-]+)\/?$/)?.[1] ?? null; }
                    catch { return null; }
                })
                .filter(Boolean);
            results.push({
                href: `${parsed.origin}${parsed.pathname}`,
                username: cardUsername,
                shortcode: match[2],
                timestamp: time?.getAttribute('datetime') ?? null,
                text: content.join('\n') || null,
                controls,
                contentType: relatedPosts.some(value => value !== match[2]) ? 'quote' : 'post',
                verified: Boolean(card.querySelector('[title="Verified"]'))
            });
            seen.add(match[2]);
        }
        return results;
        }
