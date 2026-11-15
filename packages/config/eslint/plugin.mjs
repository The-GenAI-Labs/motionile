import noComments from "./rules/no-comments.mjs";
import noPrototypePollution from "./rules/no-prototype-pollution.mjs";

const motionilePlugin = {
  meta: { name: "@motionile/eslint-plugin" },
  rules: {
    "no-comments": noComments,
    "no-prototype-pollution": noPrototypePollution,
  },
};

export default motionilePlugin;
