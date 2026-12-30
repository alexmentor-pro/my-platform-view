/** People's names in the interface (08.12.2026): a student is greeted by the first name only,
 *  in Latin letters in the English interface (Ксения → Ksenia), as stored in Russian. */

// Endings of Russian surnames: "Пугачева Ксения" starts with the surname, "Ксения Пугачева" does not.
const SURNAME = /(ов|ова|ев|ева|ёв|ёва|ин|ина|ын|ына|ский|ская|цкий|цкая|ской|ко|ук|юк|ак|як|ич|енко|их|ых|ян|дзе|швили)$/i;
// Common first names that end like surnames (Марина, Ирина, Полина, Кристина, Алина …).
const NAME_ENDING_LIKE_SURNAME = /^(марина|ирина|полина|кристина|алина|карина|арина|галина|нина|дина|ангелина|валентина|екатерина|регина|римма|элина|альбина|снежана|зарина|фаина|эвелина|людмила|марьяна|ульяна|диана|амина|розалина|иван|никита|данил|кирилл|ростислав|станислав|мирослав)$/i;

const isSurname = (w: string) => SURNAME.test(w) && !NAME_ENDING_LIKE_SURNAME.test(w);

// Common first names (10.12.2026): a surname without a typical ending («Сурай Елена») is told apart
// from the name by this list. The teacher can always set «Как обращаться» in the student card.
const FIRST_NAMES = new Set(
  (
    "александра алёна алена алина алиса алла анастасия ангелина анна антонина арина варвара" +
    "валентина валерия вера вероника виктория виолетта галина дарина дарья диана дина ева евгения " +
    "екатерина елена елизавета есения жанна зарина злата зоя инна ирина камилла карина кира кристина ксения " +
    "лариса лейла лиана лидия лилия любовь людмила майя маргарита марина мария марьяна милана мирослава " +
    "надежда наталия наталья ника нина оксана олеся ольга полина раиса регина римма сабина светлана снежана " +
    "софия софья станислава таисия тамара татьяна ульяна эвелина элина эльвира юлия яна ярослава " +
    "александр алексей анатолий андрей антон аркадий арсений артём артем артур богдан борис вадим валентин " +
    "валерий василий виктор виталий владимир владислав всеволод вячеслав георгий герман глеб григорий давид " +
    "даниил данил данила денис дмитрий евгений егор елисей захар иван игорь илья кирилл константин лев леонид " +
    "макар максим марк матвей михаил никита николай олег павел пётр петр платон роман руслан савелий семён " +
    "семен сергей степан тимофей тимур фёдор федор филипп эдуард эмиль юрий ян ярослав"
  ).split(" "),
);
const isFirstName = (w: string) => FIRST_NAMES.has(w.toLowerCase());

/** The first name from "Фамилия Имя", "Имя Фамилия" or a single word. */
export function firstName(full: string): string {
  const words = full.trim().split(/\s+/).filter(Boolean);
  if (words.length < 2) return words[0] ?? "";
  const [a, b] = [words[0]!, words[1]!];
  if (isFirstName(a) && !isFirstName(b)) return a;
  if (isFirstName(b) && !isFirstName(a)) return b;
  if (isSurname(a) && !isSurname(b)) return b;
  return a;
}

const MAP: Record<string, string> = {
  а: "a", б: "b", в: "v", г: "g", д: "d", е: "e", ё: "yo", ж: "zh", з: "z", и: "i", й: "y", к: "k", л: "l",
  м: "m", н: "n", о: "o", п: "p", р: "r", с: "s", т: "t", у: "u", ф: "f", х: "kh", ц: "ts", ч: "ch", ш: "sh",
  щ: "shch", ъ: "", ы: "y", ь: "", э: "e", ю: "yu", я: "ya",
};

/** Russian → Latin the way names are usually spelt: Ксения → Ksenia, Дарья → Daria, Максим → Maxim,
 *  Дмитрий → Dmitry, Юлия → Yulia. Latin names pass through. */
export function translit(s: string): string {
  const out = s
    .toLowerCase()
    .replace(/[иь]я/g, "ia") // Ксения, Мария, Дарья, Наталья
    .replace(/ий(?=$|[\s-])/g, "y") // Дмитрий, Евгений, Арсений (\b does not see Cyrillic)
    .replace(/андр(?=$|[\s-])/g, "ander") // Александр → Alexander
    .replace(/(?<=[а-яё])кс/g, "x") // Максим, Александр (not at the start: Ксения)
    .replace(/[а-яё]/g, (c) => MAP[c] ?? c);
  // capitals back as in the original (first letter of each part)
  return out.replace(/(^|[\s-])([a-z])/g, (_m, p: string, c: string) => p + c.toUpperCase());
}
