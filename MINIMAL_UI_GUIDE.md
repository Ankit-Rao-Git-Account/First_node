# 📄 Minimal UI - Google Docs Style

## ✨ Design Philosophy

**"Invisible until needed"** - Progressive disclosure with elegant simplicity.

Inspired by: Google Docs + Notion + Linear

## 🎯 Core Principles

### 1. **Progressive Disclosure**
- Everything starts collapsed
- Expands smoothly on click
- Only one section active at a time
- Information reveals gracefully

### 2. **Breathing Room**
- Generous white space (24-32px margins)
- Clean borders (1px, subtle gray)
- Comfortable padding (16-24px)
- Nothing feels cramped

### 3. **Subtle Hierarchy**
- Typography does the work (Inter font)
- Font sizes: 11px → 16px range
- Font weights: 400 (regular) → 600 (semibold)
- Colors: Black → Gray → Light gray

### 4. **Focused Interactions**
- One primary action visible
- Secondary actions hidden until needed
- Clear visual feedback
- Smooth 250ms transitions

### 5. **Information Scent**
- Preview text shows what's inside
- Metadata visible before expanding
- Stats always visible (hours, confidence)
- Status badges for quick scanning

## 🎨 Visual Design

### Color Palette
```css
Background:    #ffffff (pure white)
Surface:       #fafafa (subtle gray)
Border:        #e5e5e5 (light gray)
Text Primary:  #171717 (near black)
Text Secondary:#737373 (medium gray)
Text Tertiary: #a3a3a3 (light gray)
Accent:        #2563eb (blue)
Success:       #16a34a (green)
Warning:       #ea580c (orange)
```

### Typography
```css
Font Family: Inter (Google Fonts)
Sizes:
  - Labels: 11px (uppercase, letter-spacing)
  - Body: 13-14px
  - Headings: 15-16px
  - Stats: 16px (tabular nums)
Weights:
  - Regular: 400
  - Medium: 500
  - Semibold: 600
```

### Spacing
```css
Micro:  4px, 8px
Small:  12px, 16px
Medium: 20px, 24px
Large:  32px, 48px
```

## 📐 Layout Structure

```
┌─────────────────────────────────────────┐
│ Header (sticky)                         │
│ ┌─────────┐                    [🔄]    │
│ │ 📦 Logo │ Requirement Studio          │
│ └─────────┘                             │
├─────────────────────────────────────────┤
│                                         │
│ ┌─────────────────────────────────────┐ │
│ │ ▶ New Analysis                      │ │ ← Collapsed
│ │   Upload or paste content           │ │
│ └─────────────────────────────────────┘ │
│                                         │
│ ┌─────────────────────────────────────┐ │
│ │ ▼ Recent Projects                   │ │ ← Expanded
│ │   12 analyses                       │ │
│ ├─────────────────────────────────────┤ │
│ │                                     │ │
│ │ ┌─────────────────────────────────┐ │ │
│ │ │ Project Name                    │ │ │
│ │ │ #42 • completed • .docx         │ │ │
│ │ │                    1,200h  92%  │ │ │
│ │ └─────────────────────────────────┘ │ │
│ │                                     │ │
│ │ ┌─────────────────────────────────┐ │ │
│ │ │ Another Project                 │ │ │
│ │ │ #41 • processing • .pdf         │ │ │
│ │ │                      800h  88%  │ │ │
│ │ └─────────────────────────────────┘ │ │
│ │                                     │ │
│ │      [◀]  Page 1 of 2  [▶]         │ │
│ └─────────────────────────────────────┘ │
│                                         │
└─────────────────────────────────────────┘
```

## 🎬 Animations

### Transitions
```css
Duration: 250ms
Easing: cubic-bezier(0.4, 0, 0.2, 1) /* ease-out */
Properties: max-height, padding, transform, opacity
```

### Collapsible Sections
```
Collapsed:
  max-height: 0
  padding: 0
  overflow: hidden

Expanded:
  max-height: 5000px (large enough)
  padding: 0 24px 24px
  overflow: hidden (still, for smooth transition)
```

### Hover Effects
```css
Cards: border-color change + subtle shadow
Buttons: background change + 1px lift
Icons: color change
```

### Chevron Rotation
```css
Collapsed: rotate(0deg)
Expanded: rotate(90deg)
Transition: 250ms
```

## 🎮 User Interactions

### Upload Section
1. **Collapsed by default**
2. Click header to expand
3. Drag & drop or click to browse
4. OR paste text in textarea
5. Click "Analyze" button
6. Section auto-collapses after submit
7. Projects section auto-expands

### Projects Section
1. **Expanded by default**
2. Shows 10 projects per page
3. Click project header to expand details
4. Only one project expanded at a time
5. Details slide down smoothly
6. Download buttons appear in details
7. Click again to collapse

### Review Workflow
1. If project needs review, details show:
   - Discovery questions with inputs
   - OR Requirements with textareas
2. Fill in answers/edits
3. Click submit button
4. Loading overlay appears
5. Project auto-refreshes after completion

## 📊 Information Density

### Project Card (Collapsed)
```
┌─────────────────────────────────────┐
│ Project Name                        │
│ #42 • completed • .docx             │
│                      1,200h    92%  │
└─────────────────────────────────────┘
```

### Project Card (Expanded)
```
┌─────────────────────────────────────┐
│ Project Name                        │
│ #42 • completed • .docx             │
│                      1,200h    92%  │
├─────────────────────────────────────┤
│ Provider: openai    Model: gpt-4   │
│ Total Hours: 1,200  Duration: 12w  │
│ Requirements: 42    Confidence: 92%│
│                                     │
│ [Download DOCX]  [Download XLSX]   │
└─────────────────────────────────────┘
```

## 🚀 Usage

### Start Server
```bash
uvicorn src.api:app --reload
```

### Access UIs
- **Minimal (Default):** http://127.0.0.1:8000/
- **Futuristic:** http://127.0.0.1:8000/futuristic
- Studio UI is available at: http://127.0.0.1:8000/

### Workflow
1. Click "New Analysis" to expand
2. Upload file or paste text
3. Click "Analyze"
4. Wait for processing
5. Click project to view details
6. Download DOCX/XLSX when ready

## ✅ Key Features

### Progressive Disclosure
- ✅ Sections start collapsed
- ✅ Smooth expand/collapse
- ✅ Chevron indicates state
- ✅ Preview text shows content

### Smart Interactions
- ✅ One project detail at a time
- ✅ Auto-collapse after actions
- ✅ Smooth page transitions
- ✅ Clear visual feedback

### Information Hierarchy
- ✅ Most important info always visible
- ✅ Details hidden until needed
- ✅ Typography creates hierarchy
- ✅ White space guides eye

### Workflow Support
- ✅ Discovery questions inline
- ✅ Requirements approval inline
- ✅ Download buttons in details
- ✅ Loading states clear

## 🎯 Comparison

### Minimal vs Futuristic

| Feature | Minimal | Futuristic |
|---------|---------|------------|
| **Background** | White | Matrix rain + particles |
| **Colors** | Subtle grays | Cyan/purple/green |
| **Animations** | 250ms smooth | 60fps canvas |
| **Density** | High (10/page) | Medium (6/page) |
| **Style** | Google Docs | Cyberpunk |
| **Complexity** | Simple | Rich |
| **Use Case** | Daily work | Demos/presentations |

## 💡 Best Practices

### When to Use Minimal UI
- ✅ Daily project management
- ✅ Quick reviews and approvals
- ✅ High-volume workflows
- ✅ Focus on content over style
- ✅ Professional client meetings

### When to Use Futuristic UI
- ✅ Sales demos
- ✅ Conference presentations
- ✅ Investor pitches
- ✅ Marketing materials
- ✅ "Wow factor" needed

## 🔧 Customization

### Change Accent Color
```css
:root {
  --accent: #2563eb; /* Change to your brand color */
}
```

### Adjust Spacing
```css
.container {
  max-width: 900px; /* Change max width */
  padding: 32px 24px; /* Adjust padding */
}
```

### Items Per Page
```javascript
const projectsPerPage = 10; /* Change to 5, 15, 20, etc. */
```

---

**The minimal UI is now your default! Clean, fast, and focused. 📄**
