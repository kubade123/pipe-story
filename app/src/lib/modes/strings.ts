// Strings of the mode pages, English and Indonesian. Keys and shape follow the
// shared catalog (pipeline/pipestory/locales/<code>.json, "ui.modes.*"), so this
// object moves into those files unchanged once the i18n layer is on main.
// `{name}` placeholders; plural messages are {one, other} chosen by `count`.

type Msg = string | { one: string; other: string };
type Tree = { [k: string]: Msg | Tree };

export const MODE_STRINGS: Record<"en" | "id", { ui: { modes: Tree } }> = {
  en: {
    ui: {
      modes: {
        tabs: { label: "Read this day as", story: "Story", data: "Data", portfolio: "Portfolio", learner: "Learner", balance: "Balance" },
        loading: "Writing the {mode} page… the first time a page is opened it is built from the day's facts.",
        failed: "Could not open the {mode} page: {error}",
        regenerate: "Rewrite this page",
        regenerating: "Rewriting…",
        readonly: "Built on your PC. Open PipeStory on the PC to confirm entries or answer questions.",
        not_built: "The PC has not built this page yet. Open the {mode} tab on the PC once and sync.",
        footer: "Facts computed from this day's data · words {writer} · {status} · {secrets} secrets sent",
        writer_template: "by the built-in template",
        writer_model: "by {model}",
        template_reason: "Built-in words: {reason}",
        notes_used: { one: "Your note fed this page.", other: "Your {count} notes fed this page." },
        softened: "Softened after your last note.",
        data: {
          title: "The numbers",
          dek: "Today against your own last 7 and 30 days.",
          metric: "Metric", today: "Today", avg7: "7-day avg", avg30: "30-day avg", change: "vs 7 days",
          high: "▲ high", low: "▼ low", first: "✦ first",
          baseline: "Baselines from {d7} of the last 7 days and {d30} of the last 30 days with data.",
          no_baseline: "Baselines appear after 3 days of data.",
          anomalies: { one: "{count} thing stood out", other: "{count} things stood out" },
          none_stood_out: "Nothing stood out from your usual.",
          hourly: "Hour by hour", hourly_label: "Minutes on screen per hour from {from}: PC{phone}. Busiest hour {peak}.",
          with_phone: " and phone",
          trend: "The last 30 days", trend_label: "Screen time per day for the last 30 days; today {today}.",
          apps: "Top apps", phone_apps: "On the phone", pc: "PC", phone: "Phone", minutes: "{n} min", no_data: "no data",
          empty: "Nothing was recorded on this day.",
        },
        portfolio: {
          title: "What you built",
          dek: "Accomplishments found in your day. Nothing enters your portfolio until you confirm it.",
          none: "No accomplishments found today. Days of meetings, learning and rest count too.",
          kinds: { project: "Project", new_file: "New file", shipped: "Shipped", note: "From your note" },
          pending: { one: "{count} waiting for you", other: "{count} waiting for you" },
          confirmed_n: { one: "{count} in your portfolio", other: "{count} in your portfolio" },
          confirm: "Confirm", edit: "Edit", reject: "Reject", undo: "Undo", save: "Save and confirm", cancel: "Cancel",
          in_portfolio: "✓ In your portfolio", rejected: "Rejected", edited: "edited",
          f_title: "Title", f_summary: "What you did", f_skills: "Skills (comma separated)",
          pushed: "pushed", tests: "tests run", deployed: "deployed", committed: "committed",
          evidence_time: "{time} on screen", evidence_span: "{from}–{to}", evidence_at: "at {at}",
          phone_work: "Also {time} of work apps on the phone.",
          rollup: "Roll-up", rollup_dek: "Your confirmed entries as résumé bullets and a LinkedIn draft. PipeStory never posts anything: copy and edit it yourself.",
          week: "This week", month: "This month", rollup_empty: "Confirm entries first: the roll-up only uses what you confirmed.",
          bullets: "Résumé bullets", linkedin: "LinkedIn draft", copy: "Copy", copied: "Copied", copy_failed: "Select the text and copy it",
          rollup_from: { one: "From {count} confirmed entry ({label}).", other: "From {count} confirmed entries ({label})." },
          error: "Could not save: {error}",
        },
        learner: {
          title: "What you learned",
          dek: "Topics from documentation, Q&A and tutorials that were on your screen, new file types and your own notes.",
          none: "No learning recorded today. Doing days count too.",
          learning: "Learning", doing: "Doing", ratio: "{pct}% learning", streak: { one: "{count}-day learning streak", other: "{count}-day learning streak" },
          longest: "longest {n}", til: "Today I learned", sources: "Sources", skills: "Skill map", skill_bar: "{skill}: {l} min learning, {d} min doing, {days} day(s)",
          review: "Review", review_dek: "Questions from earlier days. Answering them a day later helps them stick.",
          no_review: "No questions due today.", show: "Show answer", hide: "Hide answer",
          remembered: "I remembered", forgot: "I forgot", skip: "Skip",
          answered: "Answered today", result: { remembered: "remembered", forgot: "forgot", skip: "skipped" },
          next_in: "next review {due}", learned_for_good: "learned for good",
          tomorrow: { one: "{count} question from today comes back tomorrow.", other: "{count} questions from today come back tomorrow." },
          from_day: "from {date}",
          kinds: { web: "read", file_type: "first time", note: "your note", phone: "phone" },
          error: "Could not save the answer: {error}",
        },
        settings: {
          legend: "Ways to read a day",
          hint: "Every day opens as a Story. Data, Portfolio, Learner and Balance are built the first time you open their tab.",
          balance: "Show the Balance tab (breaks, late nights, gentle ideas)",
          sites: "Extra sites that count as learning (one per line)",
          sites_hint: "Documentation, Q&A and tutorial sites are known already; add your company wiki or course site here.",
        },
        balance: {
          title: "Your rhythm",
          dek: "Breaks, late nights and focus. Ideas, never orders.",
          breaks: "breaks", longest_break: "longest break", stretch: "longest stretch", after_23: "after 23:00", focus: "focused",
          fragmented: "hours of switching", phone: "on the phone", pickups: "pickups", late_nights: "late nights this week",
          stretch_span: "{from}–{to}", ideas: "Gentle ideas", breaks_list: "Breaks", day: "The day",
        },
      },
    },
  },
  id: {
    ui: {
      modes: {
        tabs: { label: "Baca hari ini sebagai", story: "Cerita", data: "Data", portfolio: "Portofolio", learner: "Belajar", balance: "Seimbang" },
        loading: "Menulis halaman {mode}… saat pertama dibuka, halaman disusun dari fakta hari ini.",
        failed: "Halaman {mode} tidak bisa dibuka: {error}",
        regenerate: "Tulis ulang halaman ini",
        regenerating: "Menulis ulang…",
        readonly: "Disusun di PC-mu. Buka PipeStory di PC untuk mengonfirmasi entri atau menjawab pertanyaan.",
        not_built: "PC belum menyusun halaman ini. Buka tab {mode} sekali di PC lalu sinkronkan.",
        footer: "Fakta dihitung dari data hari ini · kata-kata {writer} · {status} · {secrets} rahasia terkirim",
        writer_template: "dari templat bawaan",
        writer_model: "oleh {model}",
        template_reason: "Kata-kata bawaan: {reason}",
        notes_used: { one: "Catatanmu ikut mengisi halaman ini.", other: "{count} catatanmu ikut mengisi halaman ini." },
        softened: "Dibuat lebih lembut setelah catatan terakhirmu.",
        data: {
          title: "Angka-angkanya",
          dek: "Hari ini dibandingkan 7 dan 30 hari terakhirmu sendiri.",
          metric: "Ukuran", today: "Hari ini", avg7: "Rata-rata 7 hari", avg30: "Rata-rata 30 hari", change: "vs 7 hari",
          high: "▲ tinggi", low: "▼ rendah", first: "✦ pertama",
          baseline: "Patokan dari {d7} dari 7 hari terakhir dan {d30} dari 30 hari terakhir yang ada datanya.",
          no_baseline: "Patokan muncul setelah 3 hari data.",
          anomalies: { one: "{count} hal menonjol", other: "{count} hal menonjol" },
          none_stood_out: "Tidak ada yang menonjol dari biasanya.",
          hourly: "Jam demi jam", hourly_label: "Menit di layar per jam sejak {from}: PC{phone}. Jam tersibuk {peak}.",
          with_phone: " dan ponsel",
          trend: "30 hari terakhir", trend_label: "Waktu layar per hari selama 30 hari terakhir; hari ini {today}.",
          apps: "Aplikasi teratas", phone_apps: "Di ponsel", pc: "PC", phone: "Ponsel", minutes: "{n} mnt", no_data: "tidak ada data",
          empty: "Tidak ada yang tercatat hari ini.",
        },
        portfolio: {
          title: "Yang kamu bangun",
          dek: "Pencapaian yang ditemukan di harimu. Tidak ada yang masuk portofolio sebelum kamu konfirmasi.",
          none: "Tidak ada pencapaian yang ditemukan hari ini. Hari rapat, belajar, dan istirahat juga berarti.",
          kinds: { project: "Proyek", new_file: "File baru", shipped: "Dirilis", note: "Dari catatanmu" },
          pending: { one: "{count} menunggumu", other: "{count} menunggumu" },
          confirmed_n: { one: "{count} di portofoliomu", other: "{count} di portofoliomu" },
          confirm: "Konfirmasi", edit: "Ubah", reject: "Tolak", undo: "Batalkan", save: "Simpan dan konfirmasi", cancel: "Batal",
          in_portfolio: "✓ Di portofoliomu", rejected: "Ditolak", edited: "diubah",
          f_title: "Judul", f_summary: "Yang kamu kerjakan", f_skills: "Keahlian (pisahkan dengan koma)",
          pushed: "di-push", tests: "tes dijalankan", deployed: "dirilis", committed: "di-commit",
          evidence_time: "{time} di layar", evidence_span: "{from}–{to}", evidence_at: "pukul {at}",
          phone_work: "Juga {time} aplikasi kerja di ponsel.",
          rollup: "Rangkuman", rollup_dek: "Entri yang kamu konfirmasi sebagai poin CV dan draf LinkedIn. PipeStory tidak pernah memposting apa pun: salin dan ubah sendiri.",
          week: "Minggu ini", month: "Bulan ini", rollup_empty: "Konfirmasi entri dulu: rangkuman hanya memakai yang kamu konfirmasi.",
          bullets: "Poin CV", linkedin: "Draf LinkedIn", copy: "Salin", copied: "Tersalin", copy_failed: "Pilih teksnya lalu salin",
          rollup_from: { one: "Dari {count} entri yang dikonfirmasi ({label}).", other: "Dari {count} entri yang dikonfirmasi ({label})." },
          error: "Tidak bisa menyimpan: {error}",
        },
        learner: {
          title: "Yang kamu pelajari",
          dek: "Topik dari dokumentasi, tanya-jawab, dan tutorial yang ada di layarmu, jenis file baru, dan catatanmu sendiri.",
          none: "Tidak ada yang dipelajari hari ini. Hari mengerjakan juga berarti.",
          learning: "Belajar", doing: "Mengerjakan", ratio: "{pct}% belajar", streak: { one: "Belajar {count} hari berturut-turut", other: "Belajar {count} hari berturut-turut" },
          longest: "terlama {n}", til: "Hari ini aku belajar", sources: "Sumber", skills: "Peta keahlian", skill_bar: "{skill}: {l} mnt belajar, {d} mnt mengerjakan, {days} hari",
          review: "Ulangan", review_dek: "Pertanyaan dari hari-hari sebelumnya. Menjawabnya sehari kemudian membantu ingatan.",
          no_review: "Tidak ada pertanyaan hari ini.", show: "Lihat jawaban", hide: "Sembunyikan jawaban",
          remembered: "Aku ingat", forgot: "Aku lupa", skip: "Lewati",
          answered: "Dijawab hari ini", result: { remembered: "ingat", forgot: "lupa", skip: "dilewati" },
          next_in: "ulangan berikutnya {due}", learned_for_good: "sudah dikuasai",
          tomorrow: { one: "{count} pertanyaan dari hari ini kembali besok.", other: "{count} pertanyaan dari hari ini kembali besok." },
          from_day: "dari {date}",
          kinds: { web: "dibaca", file_type: "pertama kali", note: "catatanmu", phone: "ponsel" },
          error: "Jawaban tidak bisa disimpan: {error}",
        },
        settings: {
          legend: "Cara membaca hari",
          hint: "Setiap hari dibuka sebagai Cerita. Data, Portofolio, Belajar, dan Seimbang disusun saat tabnya pertama kali dibuka.",
          balance: "Tampilkan tab Seimbang (jeda, malam larut, ide-ide lembut)",
          sites: "Situs tambahan yang dihitung sebagai belajar (satu per baris)",
          sites_hint: "Situs dokumentasi, tanya-jawab, dan tutorial sudah dikenali; tambahkan wiki kantor atau situs kursusmu di sini.",
        },
        balance: {
          title: "Iramamu",
          dek: "Jeda, malam larut, dan fokus. Sekadar ide, bukan perintah.",
          breaks: "jeda", longest_break: "jeda terlama", stretch: "rentang terlama", after_23: "setelah 23:00", focus: "terfokus",
          fragmented: "jam pindah-pindah", phone: "di ponsel", pickups: "kali ambil ponsel", late_nights: "malam larut minggu ini",
          stretch_span: "{from}–{to}", ideas: "Ide-ide lembut", breaks_list: "Jeda", day: "Harinya",
        },
      },
    },
  },
};

export function modeLang(): "en" | "id" {
  const l = (typeof document !== "undefined" ? document.documentElement.lang : "") || "en";
  return l.toLowerCase().startsWith("id") ? "id" : "en";
}

function lookup(lang: "en" | "id", key: string): Msg | undefined {
  let cur: unknown = MODE_STRINGS[lang];
  for (const p of key.split(".")) {
    if (!cur || typeof cur !== "object" || !(p in (cur as Tree))) return undefined;
    cur = (cur as Tree)[p];
  }
  return cur as Msg | undefined;
}

/** `mt("ui.modes.data.title")`, `mt("ui.modes.notes_used", { count: 2 })`. */
export function mt(key: string, params?: Record<string, unknown>, lang: "en" | "id" = modeLang()): string {
  let m = lookup(lang, key) ?? lookup("en", key);
  if (m === undefined) return key;
  if (typeof m === "object") {
    const n = Number(params?.count ?? 0);
    m = lang === "id" ? m.other : n === 1 ? m.one : m.other;
  }
  return params ? (m as string).replace(/\{(\w+)\}/g, (all, k) => (k in params ? String(params[k]) : all)) : (m as string);
}
