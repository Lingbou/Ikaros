"""Entry point for the self-contained CLI shipped in desktop resources."""
import sys

if sys.argv[1:2] == ["__terminal__"]:
    from freehand.terminal_child import main
    main()
else:
    from freehand.cli import main
    raise SystemExit(main())
