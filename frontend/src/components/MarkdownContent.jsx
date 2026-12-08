function renderInline(text) {
  if (!text) return "";
  const parts = text.split(/(\*\*.*?\*\*|`.*?`)/g);
  return parts.map((part, index) => {
    if (part.startsWith("**") && part.endsWith("**")) {
      return <strong key={index}>{part.slice(2, -2)}</strong>;
    }
    if (part.startsWith("`") && part.endsWith("`")) {
      return (
        <code key={index} className="inline-code">
          {part.slice(1, -1)}
        </code>
      );
    }
    return part;
  });
}

function MarkdownContent({ content = "" }) {
  if (!content) return null;

  const blocks = content.split(/\n\n+/);

  return (
    <div className="markdown-content">
      {blocks.map((block, idx) => {
        const trimmed = block.trim();
        if (trimmed.startsWith("```")) {
          const lines = trimmed.split("\n");
          const code = (lines.length > 2 ? lines.slice(1, -1) : lines.slice(1)).join("\n");
          return (
            <pre key={idx} className="chat-code-block">
              <code>{code}</code>
            </pre>
          );
        }
        if (trimmed.startsWith("- ") || trimmed.startsWith("* ")) {
          const items = trimmed.split(/\n[-*]\s+/).filter(Boolean);
          return (
            <ul key={idx} className="chat-list">
              {items.map((item, itemIdx) => (
                <li key={itemIdx}>{renderInline(item)}</li>
              ))}
            </ul>
          );
        }
        if (/^\d+\.\s+/.test(trimmed)) {
          const items = trimmed.split(/\n\d+\.\s+/).filter(Boolean);
          return (
            <ol key={idx} className="chat-list">
              {items.map((item, itemIdx) => (
                <li key={itemIdx}>{renderInline(item)}</li>
              ))}
            </ol>
          );
        }
        return <p key={idx}>{renderInline(trimmed)}</p>;
      })}
    </div>
  );
}

export default MarkdownContent;
