/** Square tile pictures (512×512 SVG, public/tiles) by tile title — site-assets/manifest.json of YeahGE Extended, 13.12.2026. */
const VOCABULARY: Record<string, string> = {
  "Module 1 · Household Chores": "/tiles/vocabulary/01-household-chores.svg",
  "Module 2 · Shopping": "/tiles/vocabulary/02-shopping.svg",
  "Module 3 · Fashion": "/tiles/vocabulary/03-fashion.svg",
  "Module 4 · Houses and Homes": "/tiles/vocabulary/04-houses-homes.svg",
  "Module 5 · Family and Friends": "/tiles/vocabulary/05-family-friends.svg",
  "Module 6 · Holidays and Celebrations": "/tiles/vocabulary/06-holidays-celebrations.svg",
  "Module 7 · City and Countryside": "/tiles/vocabulary/07-city-countryside.svg",
  "Module 8 · Healthy Lifestyle": "/tiles/vocabulary/08-healthy-lifestyle.svg",
  "Module 9 · Sports": "/tiles/vocabulary/09-sports.svg",
  "Module 10 · Hobbies": "/tiles/vocabulary/10-hobbies.svg",
  "Module 11 · Art and Music": "/tiles/vocabulary/11-art-music.svg",
  "Module 12 · Science and Space": "/tiles/vocabulary/12-science-space.svg",
  "Module 13 · Technologies": "/tiles/vocabulary/13-technologies.svg",
  "Module 14 · Nature and Weather": "/tiles/vocabulary/14-nature-weather.svg",
  "Module 15 · Global Issues": "/tiles/vocabulary/15-global-issues.svg",
  "Module 16 · Work and Business": "/tiles/vocabulary/16-work-business.svg",
  "Module 17 · School and Languages": "/tiles/vocabulary/17-school-languages.svg",
  "Module 18 · University and Volunteering": "/tiles/vocabulary/18-university-volunteering.svg",
  "Module 19 · Travelling": "/tiles/vocabulary/19-travelling.svg",
  "Module 20 · Russian History and Culture": "/tiles/vocabulary/20-russian-history-culture.svg",
};
const MATERIALS: Record<string, string> = {
  "Notes by topic": "/tiles/materials/webinar-notes.svg",
  "Workbook": "/tiles/materials/workbook.svg",
  "Grammar Video Course": "/tiles/materials/grammar-video-course.svg",
  "Vocabulary Database": "/tiles/materials/vocabulary-database.svg",
  // two versions since 22.12.2026: the teacher chooses which one to give
  "Vocabulary Database (YeahGE, 20 topics)": "/tiles/materials/vocabulary-database.svg",
  "Vocabulary Database (ЕГЭ, 12 topics)": "/tiles/materials/vocabulary-database.svg",
  "Verbs and Word Formation Database": "/tiles/materials/verbs-word-formation-database.svg",
  "Email | Essay | Speaking: 4 structures": "/tiles/materials/email-essay-speaking-structures.svg",
  "Algorithms": "/tiles/materials/algorithms.svg",
  "Exam Practice Book": "/tiles/materials/exam-practice-book.svg",
  "Speaking Section Training": "/tiles/materials/speaking-section-training.svg",
};

/** The picture for a Materials tile or a Vocabulary Database topic, if there is one. */
export function tileImage(title: string): string | undefined {
  const key = title.trim();
  return MATERIALS[key] ?? VOCABULARY[key];
}
