// Predictions as bets (F2) and the story rating (I1): the types shared by the desktop app.
// The data is the pipeline's (pipeline/pipestory/bets.py, ratings.py); nothing here invents text.

export type Verdict = "hit" | "miss" | "unknown";
export type Side = "agree" | "disagree";

export interface BetResult {
  date: string;
  prediction: string;
  verdict: Verdict;
  side: Side | null;
  /** did the owner call it: null with no side taken or nothing settled */
  you_right: boolean | null;
}
export interface BetScore {
  narrator: { hit: number; of: number };
  you: { right: number; of: number };
  unknown: number;
}
export interface BetsShow {
  date: string;
  /** the bet of the day before, settled by this day */
  yesterday: BetResult | null;
  /** this episode's own prediction: only a prediction with a claim can be bet on */
  own: { checkable: boolean; side: Side | null };
  score: BetScore;
}

export type Rating = "yes" | "so" | "no";
export const REASONS = ["too_long", "wrong_fact", "not_funny", "too_shallow", "other"] as const;
export type Reason = (typeof REASONS)[number];
export interface RatingRow { rating: Rating; reasons: Reason[]; ms: number }
export interface RatingSummary {
  days: number; total: number; yes: number; so: number; no: number;
  reasons: { reason: Reason; n: number }[];
}

/** One episode day's bets and rating as a screen shows it. The desktop reads it from the pipeline, the phone
 *  from its saved copy of the PC's answer (taps wait in a queue for the PC: `pending`). */
export interface FeedbackView {
  /** the bet of the day before, settled by this day */
  yesterday: { date: string; prediction: string; verdict: Verdict; you_right?: boolean | null } | null;
  /** only a prediction with a claim can be bet on */
  checkable: boolean;
  side: Side | null;
  rating: { rating: Rating; reasons: Reason[] } | null;
  score: BetScore | null;
  pending?: number;
}
export interface FeedbackSource {
  read: (date: string) => Promise<FeedbackView>;
  side: (date: string, side: Side | "none") => Promise<FeedbackView>;
  rate: (date: string, rating: Rating | "none", reasons: Reason[]) => Promise<FeedbackView>;
}
