/** SEO helpers: page titles, descriptions, sitemap XML and JSON-LD. */
import type { SitemapEntry, TopicPage } from './api.ts';
import { topicPath } from './routes.ts';
import { clip } from './text.ts';

/** Brand shown in titles. The public site never mentions the internal system or the thesis (ADR-0046). */
export const siteName = 'Trend Gì';

/** Tagline used on the home page and as the default description. */
export const tagline = 'Mạng xã hội Việt Nam đang bàn tán gì hôm nay? Xu hướng từ TikTok, YouTube, Facebook, Threads và báo chí, cập nhật mỗi 6 giờ.';

/** "<page> - Trend Gì", or the brand alone. */
export function pageTitle(title?: string): string {
  return title ? `${title} - ${siteName}` : `${siteName} · Xu hướng mạng xã hội Việt Nam hôm nay`;
}

/** Meta description of a topic: its development line, then its summary. */
export function topicDescription(topic: Pick<TopicPage, 'name' | 'development' | 'summary'>): string {
  const parts = [topic.development, topic.summary].filter((part): part is string => Boolean(part));
  return clip(parts.length ? parts.join('. ') : `Diễn biến và thảo luận về ${topic.name} trên mạng xã hội Việt Nam.`, 160);
}

/** Escape text for XML. */
function xml(text: string): string {
  return text.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;').replace(/'/g, '&apos;');
}

/**
 * Build sitemap.xml for the fixed pages and every public topic.
 * @param origin Site origin without trailing slash, for example "https://trendgi.io.vn".
 */
export function sitemapXml(origin: string, topics: readonly SitemapEntry[]): string {
  const fixed = ['/', '/luu-tru', '/gioi-thieu', '/phuong-phap'].map(path => `  <url><loc>${xml(origin + (path === '/' ? '' : path))}</loc></url>`);
  const pages = topics.map(topic => `  <url><loc>${xml(origin + topicPath(topic))}</loc><lastmod>${xml(topic.updated_at)}</lastmod></url>`);
  return `<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n${[...fixed, ...pages].join('\n')}\n</urlset>\n`;
}

/** robots.txt allowing everything and pointing at the sitemap. */
export function robotsTxt(origin: string): string {
  return `User-agent: *\nAllow: /\n\nSitemap: ${origin}/sitemap.xml\n`;
}

/**
 * JSON-LD for a topic page: an Article plus its breadcrumb.
 * @returns A JSON string safe to embed in a script tag.
 */
export function topicJsonLd(origin: string, topic: TopicPage): string {
  const url = origin + topicPath(topic);
  const graph = [
    { '@type': 'Article', headline: topic.name, description: topicDescription(topic), datePublished: topic.created_at, dateModified: topic.last_seen_at,
      inLanguage: 'vi-VN', mainEntityOfPage: url, publisher: { '@type': 'Organization', name: siteName, url: origin } },
    { '@type': 'BreadcrumbList', itemListElement: [
      { '@type': 'ListItem', position: 1, name: 'Hôm nay', item: `${origin}/` },
      { '@type': 'ListItem', position: 2, name: topic.name, item: url },
    ] },
  ];
  // "<" is escaped so a name containing "</script>" cannot end the tag.
  return JSON.stringify({ '@context': 'https://schema.org', '@graph': graph }).replace(/</g, '\\u003c');
}
