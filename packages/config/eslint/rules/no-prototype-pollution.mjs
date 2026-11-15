import ts from "typescript";

const DANGEROUS_KEYS = new Set(["__proto__", "constructor", "prototype"]);
const PROTO = "__proto__";

const staticKeyName = (node) => {
  if (node.type === "Literal") {
    return String(node.value);
  }
  if (node.type === "TemplateLiteral" && node.expressions.length === 0) {
    return node.quasis[0]?.value.cooked ?? null;
  }
  return null;
};

const propertyName = (member) => {
  if (!member.computed && member.property.type === "Identifier") {
    return member.property.name;
  }
  if (member.computed) {
    return staticKeyName(member.property);
  }
  return null;
};

const isNumericExpression = (node) =>
  (node.type === "Literal" && typeof node.value === "number") ||
  (node.type === "UnaryExpression" &&
    node.operator === "-" &&
    isNumericExpression(node.argument)) ||
  (node.type === "UpdateExpression" && node.argument.type === "Identifier");

const typeIsSafeKey = (type, checker) => {
  if (type.isUnion()) {
    return type.types.every((member) => typeIsSafeKey(member, checker));
  }
  const flags = type.getFlags();
  if (flags & (ts.TypeFlags.NumberLike | ts.TypeFlags.ESSymbolLike | ts.TypeFlags.BooleanLike)) {
    return true;
  }
  if (flags & ts.TypeFlags.StringLiteral) {
    return !DANGEROUS_KEYS.has(type.value);
  }
  if (flags & ts.TypeFlags.Never) {
    return true;
  }
  if (flags & ts.TypeFlags.TypeParameter) {
    const constraint = checker.getBaseConstraintOfType(type);
    return constraint !== undefined && constraint !== type && typeIsSafeKey(constraint, checker);
  }
  return false;
};

const isWriteTarget = (node) => {
  const parent = node.parent;
  if (parent.type === "AssignmentExpression" && parent.left === node) {
    return true;
  }
  if (parent.type === "UpdateExpression") {
    return true;
  }
  if (parent.type === "UnaryExpression" && parent.operator === "delete") {
    return false;
  }
  if (
    (parent.type === "ForInStatement" || parent.type === "ForOfStatement") &&
    parent.left === node
  ) {
    return true;
  }
  if (
    parent.type === "Property" &&
    parent.value === node &&
    parent.parent.type === "ObjectPattern"
  ) {
    return true;
  }
  if (parent.type === "ArrayPattern" || parent.type === "RestElement") {
    return true;
  }
  return parent.type === "AssignmentPattern" && parent.left === node;
};

const KEYED_WRITES = new Set(["Reflect.set", "Reflect.defineProperty", "Object.defineProperty"]);
const PROPERTY_MAP_WRITES = new Set(["Object.defineProperties", "Object.create"]);

const writeChainRoot = (node) => {
  let current = node;
  while (current.parent.type === "MemberExpression" && current.parent.object === current) {
    current = current.parent;
  }
  return current;
};

const calleeName = (callee) =>
  callee.type === "MemberExpression" &&
  !callee.computed &&
  callee.object.type === "Identifier" &&
  callee.property.type === "Identifier"
    ? `${callee.object.name}.${callee.property.name}`
    : null;

const noPrototypePollution = {
  meta: {
    type: "problem",
    docs: {
      description:
        "Disallow __proto__ and writes through computed keys that may come from untrusted input",
    },
    schema: [],
    messages: {
      proto:
        "Do not use __proto__. Use Object.getPrototypeOf, Object.setPrototypeOf or Object.create(null) explicitly.",
      computedWrite:
        "Do not write to an object through a computed key that can be any string. Use a Map, an object created with Object.create(null) behind a typed helper, or a key typed as a union of known names.",
      dynamicProperties:
        "Pass Object.defineProperties and Object.create an object literal whose keys are known names, never a map built from input.",
    },
  },
  create(context) {
    const services = context.sourceCode.parserServices;
    const typed = Boolean(services?.program && services.esTreeNodeToTSNodeMap);
    const checker = typed ? services.program.getTypeChecker() : null;

    const keyIsSafe = (key) => {
      const name = staticKeyName(key);
      if (name !== null) {
        return !DANGEROUS_KEYS.has(name);
      }
      if (isNumericExpression(key)) {
        return true;
      }
      if (!checker) {
        return false;
      }
      const type = checker.getTypeAtLocation(services.esTreeNodeToTSNodeMap.get(key));
      return typeIsSafeKey(type, checker);
    };

    const staticPropertyMap = (node) =>
      node.type === "ObjectExpression" &&
      node.properties.every(
        (property) =>
          property.type === "Property" &&
          (property.computed
            ? keyIsSafe(property.key)
            : !DANGEROUS_KEYS.has(
                property.key.type === "Identifier"
                  ? property.key.name
                  : String(staticKeyName(property.key)),
              )),
      );

    return {
      MemberExpression(node) {
        if (propertyName(node) === PROTO) {
          context.report({ node: node.property, messageId: "proto" });
          return;
        }
        if (node.computed && isWriteTarget(writeChainRoot(node)) && !keyIsSafe(node.property)) {
          context.report({ node: node.property, messageId: "computedWrite" });
        }
      },
      CallExpression(node) {
        const name = calleeName(node.callee);
        if (name === null) {
          return;
        }
        const [, second] = node.arguments;
        if (KEYED_WRITES.has(name)) {
          if (second === undefined || second.type === "SpreadElement" || !keyIsSafe(second)) {
            context.report({ node: second ?? node, messageId: "computedWrite" });
          }
          return;
        }
        if (
          PROPERTY_MAP_WRITES.has(name) &&
          second !== undefined &&
          (second.type === "SpreadElement" || !staticPropertyMap(second))
        ) {
          context.report({ node: second, messageId: "dynamicProperties" });
        }
      },
      Property(node) {
        const name =
          !node.computed && node.key.type === "Identifier"
            ? node.key.name
            : staticKeyName(node.key);
        if (name === PROTO) {
          context.report({ node: node.key, messageId: "proto" });
        }
      },
      Identifier(node) {
        if (
          node.name === PROTO &&
          node.parent.type !== "MemberExpression" &&
          node.parent.type !== "Property"
        ) {
          context.report({ node, messageId: "proto" });
        }
      },
    };
  },
};

export default noPrototypePollution;
