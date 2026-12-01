import { PlusIcon } from "lucide-react";

const questions = [
  {
    question: "What does Motionile make?",
    answer:
      "Narrated, animated explainer videos from 10 seconds to 2 minutes long, from any topic or question. It also makes product demos, feature highlights, promos, launches, tutorials, listicles, data stories, changelogs, event invites and quote cards.",
  },
  {
    question: "Do I see the video before I pay for it?",
    answer:
      "You see the storyboard and its credit cost first. Read and edit every scene, then approve it. Nothing renders until you do.",
  },
  {
    question: "Which shapes and channels does it support?",
    answer:
      "One storyboard renders to 16:9, 9:16 and 1:1. Motionile publishes through the official APIs of YouTube, TikTok, Instagram, Facebook Pages, LinkedIn, Threads, X and four blogging platforms, or schedules the post for later.",
  },
  {
    question: "Can I use it from Claude or ChatGPT?",
    answer:
      "Yes. Connect Motionile through its MCP server, choose what the assistant may do on the consent screen and set a daily credit limit for the connection.",
  },
  {
    question: "How is it priced?",
    answer:
      "Pay only for what you generate with credits, or subscribe for a monthly allowance. Prices are shown in INR, including GST, at checkout. Credits you buy never expire.",
  },
  {
    question: "Is the use of AI disclosed?",
    answer:
      "Yes. Every video carries an AI-disclosure label, and every rendition is signed with C2PA content credentials.",
  },
] as const;

export function FaqList() {
  return (
    <section id="faq" aria-labelledby="faq-title" className="bg-surface py-20 sm:py-28">
      <div className="mx-auto grid w-full max-w-7xl gap-10 px-4 sm:px-6 lg:grid-cols-[minmax(0,1fr)_minmax(0,1.6fr)] lg:gap-16">
        <h2
          id="faq-title"
          className="type-display text-[clamp(2.25rem,4.4vw,3.75rem)] text-balance"
        >
          Questions, answered
        </h2>
        <div className="border-t border-foreground/15">
          {questions.map((item) => (
            <details key={item.question} className="group border-b border-foreground/15">
              <summary className="flex cursor-pointer list-none items-center justify-between gap-6 py-5 text-lg font-medium focus-visible:ring-[3px] focus-visible:ring-ring focus-visible:outline-none [&::-webkit-details-marker]:hidden">
                {item.question}
                <PlusIcon
                  aria-hidden="true"
                  className="size-5 shrink-0 transition-transform duration-300 group-open:rotate-45 motion-reduce:transition-none"
                />
              </summary>
              <p className="max-w-2xl pb-6 text-subtle-foreground">{item.answer}</p>
            </details>
          ))}
        </div>
      </div>
    </section>
  );
}
