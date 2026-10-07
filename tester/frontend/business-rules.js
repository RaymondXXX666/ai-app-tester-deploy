/* Keep parsing identical to backend/business_rules.py; shared fixtures test both. */
function parseBusinessRules(text) {
    const marker = /^(?:(?:[•●▪*\-]|[0-9]+[.)])\s+|[0-9]+、\s*)/;
    const lines = text.split(/\r\n|[\n\r\v\f\x1c-\x1e\x85\u2028\u2029]/);
    const listed = lines.some(line => marker.test(line.trim()));
    const groups = [];
    lines.forEach((value, index) => {
        if (!value.trim()) {
            if (listed && groups.length) groups[groups.length - 1].values.push(value);
            return;
        }
        if (!listed || !groups.length || marker.test(value.trim())) {
            groups.push({line: index + 1, values: [value]});
        } else {
            groups[groups.length - 1].values.push(value);
        }
    });
    return groups.map((group, index) => ({
        id: `R${index + 1}`, line: group.line, text: group.values.join("\n").trim(), source: "user_text"
    }));
}

if (typeof module !== "undefined") module.exports = {parseBusinessRules};
