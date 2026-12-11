// The desktop's FeedbackSource: bets and ratings through the pipeline (pipestory/bets.py, ratings.py).
import { betsShow, betsSide, ratingGet, ratingSet } from "./api";
import type { FeedbackSource, FeedbackView } from "./bets";

async function read(date: string): Promise<FeedbackView> {
  const [b, r] = await Promise.all([betsShow(date), ratingGet(date)]);
  return {
    yesterday: b.yesterday && { date: b.yesterday.date, prediction: b.yesterday.prediction, verdict: b.yesterday.verdict, you_right: b.yesterday.you_right },
    checkable: b.own.checkable,
    side: b.own.side,
    rating: r ? { rating: r.rating, reasons: r.reasons } : null,
    score: b.score,
  };
}

export const desktopFeedback: FeedbackSource = {
  read,
  side: async (date, side) => { await betsSide(date, side); return read(date); },
  rate: async (date, rating, reasons) => { await ratingSet(date, rating, reasons); return read(date); },
};
