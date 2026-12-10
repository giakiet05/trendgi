// Content collections of the documentation site (ADR-0054): Starlight's docs collection with its default schema.
import { defineCollection } from 'astro:content';
import { docsLoader } from '@astrojs/starlight/loaders';
import { docsSchema } from '@astrojs/starlight/schema';

/** The single `docs` collection read from `src/content/docs/<locale>/...`. */
export const collections = {
  docs: defineCollection({ loader: docsLoader(), schema: docsSchema() }),
};
