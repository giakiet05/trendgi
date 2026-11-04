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
            // Keep only attachment images owned by this post, not profile avatars or quoted cards.
            const images = [];
            let unloaded = false;
            for (const image of card.querySelectorAll('img')) {
                const anchor = image.closest('a[href]');
                if (/profile picture|avatar/i.test(image.alt || '')) continue;
                if (anchor && /^\/@[^/]+\/?$/.test(new URL(anchor.href).pathname)) continue;
                if ((image.naturalWidth || image.width) > 0 && (image.naturalWidth || image.width) <= 64) continue;
                let quoted = false;
                for (let parent = image.parentElement; parent && parent !== card; parent = parent.parentElement) {
                    const ids = [...parent.querySelectorAll('a[href*="/post/"]')]
                        .map(node => new URL(node.href).pathname.match(/\/post\/([A-Za-z0-9_-]+)/)?.[1]).filter(Boolean);
                    if (ids.length && ids.every(id => id !== match[2])) { quoted = true; break; }
                }
                if (quoted) continue;
                const source = image.currentSrc || image.src;
                if (!source || !source.startsWith('https://')) { unloaded = true; continue; }
                if (!images.includes(source)) images.push(source);
            }
            const galleryLabels = [...card.querySelectorAll('[aria-label]')].map(node => node.getAttribute('aria-label') || '');
            const counts = galleryLabels.map(label => label.match(/(?:^|\s)(\d+)\s*(?:of|\/)\s*(\d+)(?:\s|$)/i))
                .filter(Boolean).map(parts => Number(parts[2]));
            const expectedImages = counts.length ? Math.max(...counts) : null;
            const hasNext = Boolean(card.querySelector('button[aria-label="Next"], [role="button"][aria-label="Next"]'));
            const incomplete = unloaded || hasNext || (expectedImages !== null && images.length < expectedImages);
            results.push({
                href: `${parsed.origin}${parsed.pathname}`,
                username: cardUsername,
                shortcode: match[2],
                timestamp: time?.getAttribute('datetime') ?? null,
                text: content.join('\n') || null,
                controls,
                contentType: relatedPosts.some(value => value !== match[2]) ? 'quote' : 'post',
                verified: Boolean(card.querySelector('[title="Verified"]')),
                images,
                expectedImages,
                mediaCompleteness: incomplete ? 'PARTIAL' : 'COMPLETE'
            });
            seen.add(match[2]);
        }
        return results;
        }
